from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.config import get_settings
from apps.api.app.db.base import Base
from apps.api.app.db.session import get_session
from apps.api.app.main import app
from apps.api.app.models.conversation import Case
from apps.api.app.models.evidence import EvidenceItem, EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ResourceType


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
            "jti": "evidence-route-test",
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    return {"Authorization": f"Bearer {token}"}


async def _seed_reviewer_evidence(session: AsyncSession) -> tuple[UUID, UUID, UUID, UUID]:
    tenant, reviewer, creator = Tenant(), User(), User()
    session.add_all((tenant, reviewer, creator))
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=reviewer.user_id)
    session.add(membership)
    await session.flush()
    session.add(
        MembershipRoleAssignment(membership_id=membership.membership_id, role="compliance_reviewer")
    )
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.flush()
    for permission in (Permission.EVIDENCE_READ, Permission.EVIDENCE_ATTEST):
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
        created_by_id=creator.user_id,
    )
    session.add(source)
    await session.flush()
    version = EvidenceSourceVersion(
        tenant_id=tenant.tenant_id,
        source_id=source.source_id,
        version_number=1,
        processing_status="ready",
    )
    session.add(version)
    await session.flush()
    source.current_source_version_id = version.source_version_id
    item = EvidenceItem(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source_id=source.source_id,
        source_version_id=version.source_version_id,
        statement="The customer states that the refund has not arrived.",
        claim_type="assertion",
        verification_status="unverified",
        materiality="high",
        locator={"page_number": 1},
        created_by_type="human",
        created_by_id=creator.user_id,
        content_hash="a" * 64,
    )
    session.add(item)
    await session.commit()
    return tenant.tenant_id, reviewer.user_id, case.case_id, item.evidence_id


@pytest.mark.asyncio
async def test_reviewer_detail_read_creates_server_receipt_used_by_attestation(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, reviewer_id, case_id, evidence_id = await _seed_reviewer_evidence(session)
    headers = _headers(user_id=reviewer_id, tenant_id=tenant_id)

    detail = await client.get(f"/api/v1/cases/{case_id}/evidence/{evidence_id}", headers=headers)
    receipt_id = detail.json()["source_view_receipt_id"]
    attestation = await client.post(
        f"/api/v1/cases/{case_id}/evidence/{evidence_id}/attestations",
        headers=headers,
        json={
            "source_view_receipt_id": receipt_id,
            "external_system_category": "payment_platform",
            "external_reference": "external-ref-1",
            "signed_statement": "I independently verified the missing refund.",
            "signed_reason": "Manual external system verification completed.",
        },
    )

    assert detail.status_code == 200
    assert receipt_id
    assert attestation.status_code == 201
    assert attestation.json()["attestation_id"]


@pytest.mark.asyncio
async def test_forged_source_view_receipt_is_rejected(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, reviewer_id, case_id, evidence_id = await _seed_reviewer_evidence(session)
    response = await client.post(
        f"/api/v1/cases/{case_id}/evidence/{evidence_id}/attestations",
        headers=_headers(user_id=reviewer_id, tenant_id=tenant_id),
        json={
            "source_view_receipt_id": str(uuid4()),
            "external_system_category": "payment_platform",
            "external_reference": "external-ref-1",
            "signed_statement": "I independently verified the missing refund.",
            "signed_reason": "Manual external system verification completed.",
        },
    )

    assert response.status_code == 409


@pytest.mark.asyncio
async def test_cross_tenant_evidence_list_is_not_disclosed(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    _, _, case_id, _ = await _seed_reviewer_evidence(session)
    tenant, user = Tenant(), User()
    session.add_all((tenant, user))
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add(
        MembershipRoleAssignment(membership_id=membership.membership_id, role="compliance_reviewer")
    )
    await session.commit()

    response = await client.get(
        f"/api/v1/cases/{case_id}/evidence",
        headers=_headers(user_id=user.user_id, tenant_id=tenant.tenant_id),
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "not_found"}
