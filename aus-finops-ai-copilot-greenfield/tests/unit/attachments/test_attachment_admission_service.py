from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import (
    AttachmentUploadReservation,
    CaseAttachment,
)
from apps.api.app.models.conversation import Case, OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.security import AuditLog, Tenant
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole, ResourceType
from apps.api.app.services.attachment_admission_service import (
    AttachmentAdmissionService,
    AttachmentLimitExceeded,
    AttachmentUploadRequest,
)
from apps.api.app.services.attachment_object_service import AttachmentObjectService


class InMemoryWriter:
    async def write(self, chunk: bytes) -> None:
        return None

    async def complete(self) -> None:
        return None

    async def abort(self) -> None:
        return None


class InMemoryAdmissionStore:
    def __init__(self) -> None:
        self.committed_keys: list[str] = []

    async def open_quarantine_writer(self, *, key: str) -> InMemoryWriter:
        return InMemoryWriter()

    async def mark_upload_committed(self, *, key: str) -> None:
        self.committed_keys.append(key)


class AllowingAuthorization:
    def __init__(self) -> None:
        self.calls: list[tuple[Permission, ResourceType, UUID]] = []

    async def require(self, actor: AuthorizedActor, permission: Permission, resource: Any) -> None:
        self.calls.append((permission, resource.resource_type, resource.resource_id))


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


async def chunks(*values: bytes) -> AsyncIterator[bytes]:
    for value in values:
        yield value


async def unreadable_chunks() -> AsyncIterator[bytes]:
    raise AssertionError("duplicate upload must not consume the new request body")
    yield b"unreachable"


async def _case_and_actor(session: AsyncSession) -> tuple[Case, AuthorizedActor]:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.commit()
    return case, AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=tenant.tenant_id,
        membership_id=uuid4(),
        roles=frozenset({HumanRole.CASE_HANDLER}),
        direct_permissions=frozenset(),
        correlation_id="test-request",
    )


@pytest.mark.asyncio
async def test_admission_creates_authoritative_records_outbox_and_audit(session: AsyncSession) -> None:
    case, actor = await _case_and_actor(session)
    store = InMemoryAdmissionStore()
    authorization = AllowingAuthorization()
    service = AttachmentAdmissionService(
        session=session,
        authorization=authorization,
        object_service=AttachmentObjectService(store),
        object_store=store,
    )

    result = await service.begin_upload(
        actor=actor,
        request=AttachmentUploadRequest(
            case_id=case.case_id,
            client_request_id="upload-1",
            declared_bytes=5,
            submitted_mime_type="application/pdf",
            content=chunks(b"hello"),
        ),
    )

    assert result.was_duplicate is False
    assert authorization.calls == [(Permission.ATTACHMENT_UPLOAD, ResourceType.CASE, case.case_id)]
    assert store.committed_keys == [result.storage_key]
    attachment = await session.get(CaseAttachment, result.attachment_id)
    source = await session.get(EvidenceSource, result.source_id)
    source_version = await session.get(EvidenceSourceVersion, result.source_version_id)
    assert attachment is not None and attachment.authoritative_bytes == 5
    assert source is not None and source.current_source_version_id is None
    assert source_version is not None and source_version.raw_storage_ref == result.storage_key
    assert len((await session.scalars(select(OutboxEvent))).all()) == 1
    assert len((await session.scalars(select(AuditLog))).all()) == 1


@pytest.mark.asyncio
async def test_duplicate_client_request_returns_existing_attachment_without_restreaming(
    session: AsyncSession,
) -> None:
    case, actor = await _case_and_actor(session)
    store = InMemoryAdmissionStore()
    service = AttachmentAdmissionService(
        session=session,
        authorization=AllowingAuthorization(),
        object_service=AttachmentObjectService(store),
        object_store=store,
    )
    request = AttachmentUploadRequest(
        case_id=case.case_id,
        client_request_id="upload-1",
        declared_bytes=5,
        submitted_mime_type="application/pdf",
        content=chunks(b"hello"),
    )
    first = await service.begin_upload(actor=actor, request=request)
    duplicate = await service.begin_upload(
        actor=actor,
        request=AttachmentUploadRequest(
            case_id=case.case_id,
            client_request_id="upload-1",
            declared_bytes=5,
            submitted_mime_type="application/pdf",
            content=unreadable_chunks(),
        ),
    )

    assert duplicate.was_duplicate is True
    assert duplicate.attachment_id == first.attachment_id
    assert len((await session.scalars(select(CaseAttachment))).all()) == 1


@pytest.mark.asyncio
async def test_total_active_byte_limit_rejects_admission_before_streaming(session: AsyncSession) -> None:
    case, actor = await _case_and_actor(session)
    session.add(
        CaseAttachment(
            tenant_id=actor.tenant_id,
            case_id=case.case_id,
            source_id=uuid4(),
            client_request_id="existing",
            authoritative_bytes=90_000_000,
        )
    )
    await session.commit()
    store = InMemoryAdmissionStore()
    service = AttachmentAdmissionService(
        session=session,
        authorization=AllowingAuthorization(),
        object_service=AttachmentObjectService(store),
        object_store=store,
    )

    with pytest.raises(AttachmentLimitExceeded, match="case byte limit"):
        await service.begin_upload(
            actor=actor,
            request=AttachmentUploadRequest(
                case_id=case.case_id,
                client_request_id="too-large-total",
                declared_bytes=20_000_000,
                submitted_mime_type="application/pdf",
                content=unreadable_chunks(),
            ),
        )

    assert not (await session.scalars(select(AttachmentUploadReservation))).all()
