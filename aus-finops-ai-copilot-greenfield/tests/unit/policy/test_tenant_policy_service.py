from collections.abc import AsyncIterator
from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.policy import (
    PolicyVersionLifecycleEvent,
    PolicyVersionLifecycleState,
    TenantPolicy,
    TenantPolicyProcessingJob,
    TenantPolicyUploadReservation,
    TenantPolicyVersion,
)
from apps.api.app.schemas.policies import TenantPolicyUploadRequest
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.attachment_object_service import AttachmentObjectService
from apps.api.app.services.tenant_policy_service import (
    PolicyUploadConflict,
    PolicyUploadLimits,
    TenantPolicyService,
)
from packages.schemas.policy_types import PolicyActivationStatus, PolicyApprovalStatus


class _Writer:
    def __init__(self) -> None:
        self.completed = False

    async def write(self, chunk: bytes) -> None:
        _ = chunk

    async def complete(self) -> None:
        self.completed = True

    async def abort(self) -> None:
        return None


class _Store:
    def __init__(self) -> None:
        self.keys: list[str] = []
        self.committed: list[str] = []

    async def open_quarantine_writer(self, *, key: str) -> _Writer:
        self.keys.append(key)
        return _Writer()

    async def mark_upload_committed(self, *, key: str) -> None:
        self.committed.append(key)


async def _stream(*chunks: bytes) -> AsyncIterator[bytes]:
    for chunk in chunks:
        yield chunk


def _actor(*, role: HumanRole = HumanRole.KNOWLEDGE_MANAGER) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=uuid4(),
        membership_id=uuid4(),
        roles=frozenset({role}),
        direct_permissions=frozenset(),
        correlation_id="policy-upload-test",
    )


def _request(*, client_request_id=None, size: int = 12) -> TenantPolicyUploadRequest:
    return TenantPolicyUploadRequest(
        client_request_id=client_request_id or uuid4(),
        title="Deposit dispute policy",
        applicability={
            "product_area": "deposits",
            "jurisdiction": "AU",
            "effective_from": date(2026, 1, 1),
        },
        original_filename="customer-policy.pdf",
        declared_content_type="application/pdf",
        declared_size_bytes=size,
    )


@pytest.mark.asyncio
async def test_policy_upload_creates_only_safe_pending_records_before_review(
    session: AsyncSession,
) -> None:
    actor = _actor()
    store = _Store()
    service = TenantPolicyService(
        session=session,
        object_service=AttachmentObjectService(store),
        object_store=store,
        limits=PolicyUploadLimits(max_file_bytes=100),
    )

    policy = await service.upload(
        actor=actor,
        tenant_id=actor.tenant_id,
        request=_request(),
        stream=_stream(b"safe policy"),
    )

    assert policy.approval_status is PolicyApprovalStatus.NOT_SUBMITTED
    assert policy.activation_status is PolicyActivationStatus.PROCESSING
    assert len(store.keys) == 1
    assert "/policy/" in store.keys[0]
    assert "customer-policy.pdf" not in store.keys[0]
    assert store.committed == store.keys
    assert len((await session.scalars(select(TenantPolicy))).all()) == 1
    assert len((await session.scalars(select(TenantPolicyVersion))).all()) == 1
    assert len((await session.scalars(select(PolicyVersionLifecycleState))).all()) == 1
    assert len((await session.scalars(select(PolicyVersionLifecycleEvent))).all()) == 1
    assert len((await session.scalars(select(TenantPolicyProcessingJob))).all()) == 1
    assert len((await session.scalars(select(OutboxEvent))).all()) == 1
    assert (await session.scalar(select(OutboxEvent.event_type))) == "policy.processing.requested"


@pytest.mark.asyncio
async def test_policy_upload_is_idempotent_without_duplicate_policy_or_job(session: AsyncSession) -> None:
    actor = _actor()
    store = _Store()
    service = TenantPolicyService(
        session=session,
        object_service=AttachmentObjectService(store),
        object_store=store,
        limits=PolicyUploadLimits(max_file_bytes=100),
    )
    request = _request()

    first = await service.upload(
        actor=actor, tenant_id=actor.tenant_id, request=request, stream=_stream(b"safe policy")
    )
    second = await service.upload(
        actor=actor, tenant_id=actor.tenant_id, request=request, stream=_stream(b"ignored")
    )

    assert second == first
    assert len((await session.scalars(select(TenantPolicyUploadReservation))).all()) == 1
    assert len((await session.scalars(select(TenantPolicy))).all()) == 1
    assert len((await session.scalars(select(TenantPolicyProcessingJob))).all()) == 1
    assert len(store.keys) == 1


@pytest.mark.asyncio
async def test_policy_upload_requires_knowledge_permission_and_explicit_limit(session: AsyncSession) -> None:
    store = _Store()
    service = TenantPolicyService(
        session=session,
        object_service=AttachmentObjectService(store),
        object_store=store,
        limits=PolicyUploadLimits(max_file_bytes=10),
    )
    unauthorized = _actor(role=HumanRole.CASE_HANDLER)

    with pytest.raises(AuthorizationDenied):
        await service.upload(
            actor=unauthorized,
            tenant_id=unauthorized.tenant_id,
            request=_request(size=1),
            stream=_stream(b"a"),
        )
    with pytest.raises(PolicyUploadConflict, match="size_limit"):
        oversized_actor = _actor()
        await service.upload(
            actor=oversized_actor,
            tenant_id=oversized_actor.tenant_id,
            request=_request(size=11),
            stream=_stream(b"a"),
        )
