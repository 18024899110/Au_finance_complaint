from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.run_events import RunEventType
from apps.api.app.security.authorization import AuthorizationService, ResourceNotFound
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import AuthorizedActor, HumanRole, ResourceType
from apps.api.app.services.conversation_service import (
    ConversationService,
    ProtectedMessageContent,
    TurnRequest,
)
from apps.api.app.services.run_lifecycle_service import RunLeaseService, RunLifecycleService
from apps.api.app.services.sse_service import ServerSentEvent, SseService
from tests.support.agent_harness import ActiveCapabilityService


class MessageProtector:
    def protect(self, *, tenant_id: UUID, plaintext: str) -> ProtectedMessageContent:
        return ProtectedMessageContent(ciphertext=f"sealed:{len(plaintext)}", key_ref="test-key")


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


async def create_completed_run(session: AsyncSession) -> tuple[AuthorizedActor, UUID]:
    tenant = Tenant()
    user = User()
    session.add_all((tenant, user))
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add(
        MembershipRoleAssignment(
            membership_id=membership.membership_id,
            role=HumanRole.CASE_HANDLER.value,
        )
    )
    await session.commit()

    authorization = AuthorizationService(SecurityRepository(session))
    actor = await authorization.resolve_human_actor(
        user_id=user.user_id,
        tenant_id=tenant.tenant_id,
        correlation_id="sse-service-test",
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
        (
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
        )
    )
    await session.commit()
    accepted = await conversations.accept_turn(
        actor=actor,
        request=TurnRequest(
            conversation_id=conversation.conversation_id,
            turn_type="initial_analysis",
            user_content="test request",
            idempotency_key="sse-service-request",
        ),
    )
    claimed = await RunLeaseService(session).claim(
        run_id=accepted.run.run_id,
        worker_id="worker-a",
        now=datetime(2026, 8, 16, tzinfo=UTC),
        lease_duration=timedelta(seconds=30),
    )
    assert not isinstance(claimed, Exception)
    running = await RunLifecycleService(session).mark_running(claimed_run=claimed)
    await RunLifecycleService(session).complete(claimed_run=running)
    return actor, accepted.run.run_id


@pytest.mark.asyncio
async def test_sse_replays_durable_events_after_cursor(session: AsyncSession) -> None:
    actor, run_id = await create_completed_run(session)
    events = [
        event
        async for event in SseService(
            RunEventRepository(session),
            AuthorizationService(SecurityRepository(session)),
            page_size=10,
        ).stream(actor=actor, run_id=run_id, after=0)
    ]

    assert [event.event_type for event in events] == [
        RunEventType.RUN_STARTED,
        RunEventType.RUN_COMPLETED,
    ]
    assert all(isinstance(event, ServerSentEvent) for event in events)
    assert events[0].event_id < events[1].event_id
    assert events[0].encode().decode("utf-8") == (
        f"id: {events[0].event_id}\nevent: run_started\ndata: {{\"code\":null}}\n\n"
    )

    replay = [
        event
        async for event in SseService(
            RunEventRepository(session),
            AuthorizationService(SecurityRepository(session)),
            page_size=10,
        ).stream(actor=actor, run_id=run_id, after=events[0].event_id)
    ]
    assert [event.event_type for event in replay] == [RunEventType.RUN_COMPLETED]


@pytest.mark.asyncio
async def test_sse_denies_a_run_without_case_read_scope(session: AsyncSession) -> None:
    actor, run_id = await create_completed_run(session)
    await session.execute(
        ResourcePermissionGrant.__table__.delete().where(
            ResourcePermissionGrant.membership_id == actor.membership_id,
            ResourcePermissionGrant.permission == Permission.CASE_READ.value,
        )
    )
    await session.commit()

    stream = SseService(
        RunEventRepository(session),
        AuthorizationService(SecurityRepository(session)),
        page_size=10,
    ).stream(actor=actor, run_id=run_id, after=0)
    with pytest.raises(ResourceNotFound):
        await anext(stream)


@pytest.mark.asyncio
async def test_sse_rejects_negative_cursors(session: AsyncSession) -> None:
    actor, run_id = await create_completed_run(session)
    stream = SseService(
        RunEventRepository(session),
        AuthorizationService(SecurityRepository(session)),
        page_size=10,
    ).stream(actor=actor, run_id=run_id, after=-1)

    with pytest.raises(ValueError, match="cursor"):
        await anext(stream)
