from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.conversation import (
    AgentRun,
    AgentRunStatus,
    Case,
    Conversation,
    ConversationMessage,
    ConversationTurn,
    MessageRole,
    OutboxEvent,
    TurnStatus,
)
from apps.api.app.models.runtime import RunEvent
from apps.api.app.models.security import Tenant
from apps.api.app.repositories.watchdog_repository import (
    CheckpointSummaryReader,
    PostgresWatchdogRepository,
)
from apps.worker.worker.runtime.recovery_policy import CheckpointSummary, RecoveryPolicy
from apps.worker.worker.watchdogs.run_watchdog import RunWatchdog

NOW = datetime(2026, 8, 16, tzinfo=UTC)


class StaticCheckpointReader(CheckpointSummaryReader):
    def __init__(self, summary: CheckpointSummary | None) -> None:
        self._summary = summary

    async def load(self, *, run_id: UUID) -> CheckpointSummary | None:
        return self._summary


@pytest.fixture
async def session_factory() -> async_sessionmaker[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


async def _create_run(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    status: AgentRunStatus,
    lease_expires_at: datetime,
    turn_status: TurnStatus = TurnStatus.RUNNING,
) -> AgentRun:
    async with session_factory() as session, session.begin():
        tenant = Tenant()
        session.add(tenant)
        await session.flush()
        case = Case(tenant_id=tenant.tenant_id)
        session.add(case)
        await session.flush()
        conversation = Conversation(tenant_id=tenant.tenant_id, case_id=case.case_id)
        session.add(conversation)
        await session.flush()
        message = ConversationMessage.from_protected_content(
            conversation_id=conversation.conversation_id,
            turn_id=None,
            role=MessageRole.USER,
            content_ciphertext="sealed",
            content_key_ref="test-key",
            content_hash="a" * 64,
            message_type="user_request",
            created_by=None,
            sequence_no=1,
        )
        session.add(message)
        await session.flush()
        turn = ConversationTurn(
            conversation_id=conversation.conversation_id,
            user_message_id=message.message_id,
            turn_type="initial_analysis",
            status=turn_status,
            idempotency_key=str(uuid4()),
            request_hash="b" * 64,
        )
        session.add(turn)
        await session.flush()
        conversation.active_turn_id = turn.turn_id
        run = AgentRun(
            tenant_id=tenant.tenant_id,
            case_id=case.case_id,
            conversation_id=conversation.conversation_id,
            turn_id=turn.turn_id,
            attempt_no=1,
            status=status,
            lease_owner="worker-before-crash",
            lease_expires_at=lease_expires_at,
            checkpoint_thread_id=str(uuid4()),
        )
        session.add(run)
        await session.flush()
        return run


@pytest.mark.asyncio
async def test_watchdog_redispatches_same_run_once(session_factory: async_sessionmaker[AsyncSession]) -> None:
    run = await _create_run(
        session_factory,
        status=AgentRunStatus.RUNNING,
        lease_expires_at=NOW - timedelta(seconds=1),
    )
    repository = PostgresWatchdogRepository(
        session_factory,
        checkpoint_reader=StaticCheckpointReader(CheckpointSummary("cp-1", "policy")),
    )
    watchdog = RunWatchdog(repository=repository, policy=RecoveryPolicy(), watchdog_id="watchdog-a")

    result = await watchdog.run_once(
        now=NOW, recovery_lease_duration=timedelta(seconds=5), batch_size=1
    )

    assert result.redispatched == 1
    assert result.failed == 0
    assert (
        await watchdog.run_once(
            now=NOW, recovery_lease_duration=timedelta(seconds=5), batch_size=1
        )
    ).leased == 0
    async with session_factory() as session:
        persisted = await session.get(AgentRun, run.run_id)
        assert persisted is not None
        assert persisted.status == AgentRunStatus.QUEUED
        assert persisted.run_id == run.run_id
        assert persisted.lease_owner is None
        assert persisted.recovery_owner is None
        outbox = list(
            await session.scalars(select(OutboxEvent).where(OutboxEvent.reference_id == run.run_id))
        )
        events = list(await session.scalars(select(RunEvent).where(RunEvent.run_id == run.run_id)))
        assert len(outbox) == 1
        assert outbox[0].event_type == "agent.run.requested"
        assert outbox[0].reference_id == run.run_id
        assert [event.event_type for event in events] == ["run_queued"]


@pytest.mark.asyncio
async def test_watchdog_never_claims_terminal_or_unexpired_runs(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    terminal = await _create_run(
        session_factory,
        status=AgentRunStatus.COMPLETED,
        lease_expires_at=NOW - timedelta(seconds=1),
    )
    active = await _create_run(
        session_factory,
        status=AgentRunStatus.RUNNING,
        lease_expires_at=NOW + timedelta(seconds=1),
    )
    repository = PostgresWatchdogRepository(
        session_factory,
        checkpoint_reader=StaticCheckpointReader(None),
    )

    assert (
        await repository.lease_expired_runs(
            watchdog_id="watchdog-a",
            now=NOW,
            recovery_lease_duration=timedelta(seconds=5),
            batch_size=10,
        )
    ) == ()
    async with session_factory() as session:
        assert (await session.get(AgentRun, terminal.run_id)).recovery_owner is None  # type: ignore[union-attr]
        assert (await session.get(AgentRun, active.run_id)).recovery_owner is None  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_watchdog_fails_an_unrecoverable_checkpoint(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run = await _create_run(
        session_factory,
        status=AgentRunStatus.RUNNING,
        lease_expires_at=NOW - timedelta(seconds=1),
    )
    repository = PostgresWatchdogRepository(
        session_factory,
        checkpoint_reader=StaticCheckpointReader(
            CheckpointSummary("cp-1", "draft", has_incomplete_non_idempotent_operation=True)
        ),
    )
    watchdog = RunWatchdog(repository=repository, policy=RecoveryPolicy(), watchdog_id="watchdog-a")

    result = await watchdog.run_once(
        now=NOW, recovery_lease_duration=timedelta(seconds=5), batch_size=1
    )

    assert result.failed == 1
    async with session_factory() as session:
        persisted = await session.get(AgentRun, run.run_id)
        assert persisted is not None
        assert persisted.status == AgentRunStatus.FAILED
        assert persisted.error_code == "unrecoverable_checkpoint"
        assert persisted.recovery_owner is None
        assert not list(await session.scalars(select(OutboxEvent).where(OutboxEvent.reference_id == run.run_id)))


@pytest.mark.asyncio
async def test_watchdog_cancels_an_expired_cancelling_run(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run = await _create_run(
        session_factory,
        status=AgentRunStatus.CANCELLING,
        lease_expires_at=NOW - timedelta(seconds=1),
        turn_status=TurnStatus.CANCELLING,
    )
    repository = PostgresWatchdogRepository(
        session_factory,
        checkpoint_reader=StaticCheckpointReader(None),
    )
    watchdog = RunWatchdog(repository=repository, policy=RecoveryPolicy(), watchdog_id="watchdog-a")

    result = await watchdog.run_once(
        now=NOW, recovery_lease_duration=timedelta(seconds=5), batch_size=1
    )

    assert result.cancelled == 1
    async with session_factory() as session:
        persisted = await session.get(AgentRun, run.run_id)
        assert persisted is not None
        assert persisted.status == AgentRunStatus.CANCELLED
        assert persisted.recovery_owner is None
        event_types = list(await session.scalars(select(RunEvent.event_type)))
        assert event_types == ["run_cancelled"]
