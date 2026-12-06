from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.config import get_settings
from apps.api.app.db.base import Base
from apps.api.app.db.session import get_session
from apps.api.app.integrations.safe_document_reader import SafeDocumentReader
from apps.api.app.main import app
from apps.api.app.models.attachment import CaseAttachment
from apps.api.app.models.conversation import Case
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.routers.attachments import (
    get_attachment_admission_service,
    get_safe_document_reader,
)
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ResourceType
from apps.api.app.services.attachment_admission_service import (
    AttachmentAdmissionResult,
    AttachmentUploadRequest,
)


class _Reader(SafeDocumentReader):
    def __init__(self) -> None:
        self.references: list[str] = []

    async def read_sanitized(self, *, sanitized_storage_ref: str) -> bytes:
        self.references.append(sanitized_storage_ref)
        return b"%PDF-safe-content"


class _AdmissionService:
    def __init__(self) -> None:
        self.streamed_chunks: list[bytes] = []

    async def begin_upload(
        self, *, actor: object, request: AttachmentUploadRequest
    ) -> AttachmentAdmissionResult:
        del actor
        async for chunk in request.content:
            self.streamed_chunks.append(chunk)
        return AttachmentAdmissionResult(
            attachment_id=uuid4(),
            source_id=uuid4(),
            source_version_id=uuid4(),
            processing_job_id=uuid4(),
            storage_key="never-expose-storage-key",
            was_duplicate=False,
        )


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


@pytest.fixture
async def client(session: AsyncSession) -> AsyncIterator[httpx.AsyncClient]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as value:
        yield value
    app.dependency_overrides.clear()


def _headers(*, user_id: UUID, tenant_id: UUID) -> dict[str, str]:
    now = datetime.now(UTC)
    settings = get_settings()
    token = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": str(user_id),
            "tenant_id": str(tenant_id),
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "jti": "attachment-route-test",
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    return {"Authorization": f"Bearer {token}"}


async def _seed_case_attachment(
    session: AsyncSession, *, status: str = "ready", failure_code: str | None = None
) -> tuple[UUID, UUID, UUID, UUID]:
    tenant, user = Tenant(), User()
    session.add_all((tenant, user))
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add(MembershipRoleAssignment(membership_id=membership.membership_id, role="case_handler"))
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.flush()
    for permission in (
        Permission.ATTACHMENT_READ,
        Permission.ATTACHMENT_REPROCESS,
        Permission.ATTACHMENT_UPLOAD,
        Permission.ATTACHMENT_QUARANTINE_REQUEST_RELEASE,
    ):
        session.add(
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case.case_id,
                permission=permission.value,
            )
        )
    source = EvidenceSource(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source_kind="attachment",
        source_role="attachment",
        created_by_type="human",
        created_by_id=user.user_id,
    )
    session.add(source)
    await session.flush()
    version = EvidenceSourceVersion(
        tenant_id=tenant.tenant_id,
        source_id=source.source_id,
        version_number=1,
        raw_storage_ref="raw-object-key-must-never-be-returned",
        sanitized_storage_ref="safe-internal-reference",
        detected_mime_type="application/pdf",
        processing_status=status,
    )
    session.add(version)
    await session.flush()
    source.current_source_version_id = version.source_version_id
    attachment = CaseAttachment(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source_id=source.source_id,
        current_source_version_id=version.source_version_id,
        pending_source_version_id=version.source_version_id if status != "ready" else None,
        processing_status=status,
        failure_code=failure_code,
        client_request_id=uuid4().hex,
    )
    session.add(attachment)
    await session.commit()
    return tenant.tenant_id, user.user_id, case.case_id, attachment.attachment_id


@pytest.mark.asyncio
async def test_attachment_read_and_content_are_case_scoped_and_never_expose_object_refs(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, user_id, case_id, attachment_id = await _seed_case_attachment(session)
    reader = _Reader()
    app.dependency_overrides[get_safe_document_reader] = lambda: reader
    headers = _headers(user_id=user_id, tenant_id=tenant_id)

    listing = await client.get(f"/api/v1/cases/{case_id}/attachments", headers=headers)
    status_response = await client.get(
        f"/api/v1/cases/{case_id}/attachments/{attachment_id}/status", headers=headers
    )
    content = await client.get(
        f"/api/v1/cases/{case_id}/attachments/{attachment_id}/content", headers=headers
    )

    assert listing.status_code == 200
    assert status_response.status_code == 200
    assert content.status_code == 200
    assert content.content == b"%PDF-safe-content"
    assert reader.references == ["safe-internal-reference"]
    assert "raw-object-key" not in listing.text + status_response.text + content.text
    assert "safe-internal-reference" not in listing.text + status_response.text + content.text


@pytest.mark.asyncio
async def test_cross_tenant_attachment_access_is_not_disclosed(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    _, _, case_id, _ = await _seed_case_attachment(session)
    other_tenant, other_user = Tenant(), User()
    session.add_all((other_tenant, other_user))
    await session.flush()
    membership = TenantMembership(tenant_id=other_tenant.tenant_id, user_id=other_user.user_id)
    session.add(membership)
    await session.flush()
    session.add(MembershipRoleAssignment(membership_id=membership.membership_id, role="case_handler"))
    await session.commit()

    response = await client.get(
        f"/api/v1/cases/{case_id}/attachments",
        headers=_headers(user_id=other_user.user_id, tenant_id=other_tenant.tenant_id),
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "not_found"}


@pytest.mark.asyncio
async def test_upload_streams_request_to_domain_service_without_storage_key(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, user_id, case_id, _ = await _seed_case_attachment(session)
    service = _AdmissionService()
    app.dependency_overrides[get_attachment_admission_service] = lambda: service

    response = await client.post(
        f"/api/v1/cases/{case_id}/attachments",
        headers={
            **_headers(user_id=user_id, tenant_id=tenant_id),
            "Idempotency-Key": "upload-request-1",
            "Content-Type": "application/pdf",
        },
        content=b"streamed-pdf-bytes",
    )

    assert response.status_code == 202
    assert service.streamed_chunks == [b"streamed-pdf-bytes"]
    assert "storage_key" not in response.json()
    assert "never-expose-storage-key" not in response.text


@pytest.mark.asyncio
async def test_reprocess_appends_a_new_version_and_rejects_repeat(client: httpx.AsyncClient, session: AsyncSession) -> None:
    tenant_id, user_id, case_id, attachment_id = await _seed_case_attachment(
        session, status="failed", failure_code="ocr_unavailable"
    )
    headers = _headers(user_id=user_id, tenant_id=tenant_id)

    first = await client.post(
        f"/api/v1/cases/{case_id}/attachments/{attachment_id}/reprocess", headers=headers
    )
    repeated = await client.post(
        f"/api/v1/cases/{case_id}/attachments/{attachment_id}/reprocess", headers=headers
    )

    assert first.status_code == 202
    assert repeated.status_code == 409
    versions = (await session.scalars(select(EvidenceSourceVersion))).all()
    assert len(versions) == 2
    attachment = await session.get(CaseAttachment, attachment_id)
    assert attachment is not None and attachment.processing_status == "uploaded"


@pytest.mark.asyncio
async def test_reprocess_rejects_failed_sources_without_an_explicit_retry_code(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, user_id, case_id, attachment_id = await _seed_case_attachment(
        session, status="failed", failure_code="parse_failed"
    )

    response = await client.post(
        f"/api/v1/cases/{case_id}/attachments/{attachment_id}/reprocess",
        headers=_headers(user_id=user_id, tenant_id=tenant_id),
    )

    assert response.status_code == 409
    versions = (await session.scalars(select(EvidenceSourceVersion))).all()
    assert len(versions) == 1


@pytest.mark.asyncio
async def test_quarantine_release_is_closed_without_a_server_preview_receipt(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, user_id, case_id, attachment_id = await _seed_case_attachment(
        session, status="quarantined"
    )

    response = await client.post(
        f"/api/v1/cases/{case_id}/attachments/{attachment_id}/quarantine-release-requests",
        headers=_headers(user_id=user_id, tenant_id=tenant_id),
        json={"safe_preview_view_proof": "client-forged"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "safe_preview_not_configured"}


@pytest.mark.asyncio
async def test_content_fails_closed_when_safe_document_reader_is_not_configured(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, user_id, case_id, attachment_id = await _seed_case_attachment(session)

    response = await client.get(
        f"/api/v1/cases/{case_id}/attachments/{attachment_id}/content",
        headers=_headers(user_id=user_id, tenant_id=tenant_id),
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "safe_document_reader_not_configured"}
