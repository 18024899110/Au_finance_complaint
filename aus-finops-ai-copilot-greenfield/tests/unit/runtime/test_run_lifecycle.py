from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import AgentRunStatus, Conversation, TurnStatus
from apps.api.app.models.runtime import RunEvent
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import HumanRole, ResourceType
from apps.api.app.services.conversation_service import (
    ConversationService,
    ProtectedMessageContent,
    TurnRequest,
)
from apps.api.app.services.run_lifecycle_service import (
    CancellationRequested,
    RunControlService,
    RunLeaseService,
    RunLifecycleService,
)
from tests.support.agent_harness import ActiveCapabilityService


class MessageProtector:
    def protect(self, *, tenant_id: UUID, plaintext: str) -> ProtectedMessageContent:
        return ProtectedMessageContent(ciphertext=f"sealed:{len(plaintext)}", key_ref="test-key")


async def create_accepted_run(session: AsyncSession):
    tenant = Tenant()
    user = User()
    session.add_all([tenant, user])
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add(
        MembershipRoleAssignment(
            membership_id=membership.membership_id, role=HumanRole.CASE_HANDLER.value
        )
    )
    await session.commit()
    authorization = AuthorizationService(SecurityRepository(session))
    actor = await authorization.resolve_human_actor(
        user_id=user.user_id, tenant_id=tenant.tenant_id, correlation_id="runtime-lifecycle-test"
    )
    await session.commit()
    conversations = ConversationService(
        session,
        authorization,
        MessageProtector(),
        ActiveCapabilityService(),
    )
    case, conversation = await conversations.create_case_with_primary_conversation(actor=actor)
    session.add_all(
        [
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case.case_id,
                permission=Permission.CASE_RUN.value,
            ),
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case.case_id,
                permission=Permission.CASE_READ.value,
            ),
        ]
    )
    await session.commit()
    accepted = await conversations.accept_turn(
        actor=actor,
        request=TurnRequest(
            conversation_id=conversation.conversation_id,
            turn_type="initial_analysis",
            user_content="test request",
            idempotency_key="runtime-lifecycle-request",
        ),
    )
    return actor, accepted


@pytest.mark.asyncio
async def test_completion_releases_active_turn_and_appends_a_terminal_event(
    session: AsyncSession,
) -> None:
    _, accepted = await create_accepted_run(session)
    now = datetime(2026, 8, 16, tzinfo=UTC)
    claimed = await RunLeaseService(session).claim(
        run_id=accepted.run.run_id,
        worker_id="worker-a",
        now=now,
        lease_duration=timedelta(seconds=30),
    )
    assert not isinstance(claimed, Exception)
    running = await RunLifecycleService(session).mark_running(claimed_run=claimed)
    response = await RunLifecycleService(session).complete(claimed_run=running)

    assert response.run_status is AgentRunStatus.COMPLETED
    assert response.turn_status is TurnStatus.COMPLETED
    assert (
        await session.scalar(
            select(Conversation.active_turn_id).where(
                Conversation.conversation_id == accepted.turn.conversation_id
            )
        )
        is None
    )
    event_types = list(
        await session.scalars(select(RunEvent.event_type).order_by(RunEvent.event_id))
    )
    assert event_types == ["run_started", "run_completed"]


@pytest.mark.asyncio
async def test_running_cancellation_waits_for_worker_safe_boundary(session: AsyncSession) -> None:
    actor, accepted = await create_accepted_run(session)
    now = datetime(2026, 8, 16, tzinfo=UTC)
    claimed = await RunLeaseService(session).claim(
        run_id=accepted.run.run_id,
        worker_id="worker-a",
        now=now,
        lease_duration=timedelta(seconds=30),
    )
    assert not isinstance(claimed, Exception)
    running = await RunLifecycleService(session).mark_running(claimed_run=claimed)

    requested = await RunControlService(
        session, AuthorizationService(SecurityRepository(session))
    ).request_cancel(actor=actor, run_id=accepted.run.run_id)
    assert requested.run_status is AgentRunStatus.CANCELLING
    with pytest.raises(CancellationRequested):
        await RunControlService(
            session, AuthorizationService(SecurityRepository(session))
        ).raise_if_requested(claimed_run=running)

    cancelled = await RunLifecycleService(session).cancel_at_safe_boundary(claimed_run=running)
    assert cancelled.run_status is AgentRunStatus.CANCELLED
    assert cancelled.turn_status is TurnStatus.CANCELLED


@pytest.mark.asyncio
async def test_resource_limit_releases_the_turn_with_a_safe_event(session: AsyncSession) -> None:
    _, accepted = await create_accepted_run(session)
    now = datetime(2026, 8, 16, tzinfo=UTC)
    claimed = await RunLeaseService(session).claim(
        run_id=accepted.run.run_id,
        worker_id="worker-a",
        now=now,
        lease_duration=timedelta(seconds=30),
    )
    assert not isinstance(claimed, Exception)
    running = await RunLifecycleService(session).mark_running(claimed_run=claimed)

    response = await RunLifecycleService(session).mark_resource_limit(
        claimed_run=running, exhausted_dimension="tool_calls"
    )

    assert response.run_status is AgentRunStatus.RESOURCE_LIMIT_REACHED
    assert response.turn_status is TurnStatus.RESOURCE_LIMIT_REACHED
    assert await session.scalar(
        select(Conversation.active_turn_id).where(
            Conversation.conversation_id == accepted.turn.conversation_id
        )
    ) is None
    assert list(await session.scalars(select(RunEvent.event_type).order_by(RunEvent.event_id))) == [
        "run_started",
        "resource_limit_reached",
    ]


@pytest.mark.asyncio
async def test_heartbeat_rejects_the_old_claim_version(session: AsyncSession) -> None:
    _, accepted = await create_accepted_run(session)
    now = datetime(2026, 8, 16, tzinfo=UTC)
    service = RunLeaseService(session)
    claimed = await service.claim(
        run_id=accepted.run.run_id,
        worker_id="worker-a",
        now=now,
        lease_duration=timedelta(seconds=30),
    )
    assert not isinstance(claimed, Exception)
    renewed = await service.heartbeat(
        claimed_run=claimed, now=now + timedelta(seconds=1), lease_duration=timedelta(seconds=30)
    )
    assert renewed.version > claimed.version
    with pytest.raises(Exception, match="lease"):
        await service.heartbeat(
            claimed_run=claimed,
            now=now + timedelta(seconds=2),
            lease_duration=timedelta(seconds=30),
        )
