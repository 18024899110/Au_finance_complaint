import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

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
from apps.worker.worker.runtime.recovery_policy import RecoveryPolicy
from apps.worker.worker.watchdogs.run_watchdog import RunWatchdog
from packages.runtime.checkpoints import CheckpointSummary

NOW = datetime(2026, 8, 16, tzinfo=UTC)


class StaticCheckpointReader(CheckpointSummaryReader):
    async def load(self, *, run_id: UUID) -> CheckpointSummary:
        return CheckpointSummary(checkpoint_id="checkpoint-1", current_node_id="policy")


class IncompleteCheckpointReader(CheckpointSummaryReader):
    async def load(self, *, run_id: UUID) -> CheckpointSummary:
        return CheckpointSummary(
            checkpoint_id="checkpoint-1",
            current_node_id="draft",
            has_incomplete_non_idempotent_operation=True,
        )


async def create_expired_run(session_factory: async_sessionmaker[AsyncSession]) -> AgentRun:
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
            status=TurnStatus.RUNNING,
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
            status=AgentRunStatus.RUNNING,
            lease_owner="crashed-worker",
            lease_expires_at=NOW - timedelta(seconds=1),
            checkpoint_thread_id=str(uuid4()),
        )
        session.add(run)
        await session.flush()
        return run


@pytest.mark.asyncio
async def test_postgres_watchdog_claims_once_and_redispatches_the_same_run() -> None:
    database_url = os.environ.get("WATCHDOG_TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("WATCHDOG_TEST_DATABASE_URL is required for isolated PostgreSQL tests")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        run = await create_expired_run(factory)
        first = PostgresWatchdogRepository(factory, checkpoint_reader=StaticCheckpointReader())
        second = PostgresWatchdogRepository(factory, checkpoint_reader=StaticCheckpointReader())

        first_claim, second_claim = await asyncio.gather(
            first.lease_expired_runs(
                watchdog_id="watchdog-a",
                now=NOW,
                recovery_lease_duration=timedelta(seconds=5),
                batch_size=1,
            ),
            second.lease_expired_runs(
                watchdog_id="watchdog-b",
                now=NOW,
                recovery_lease_duration=timedelta(seconds=5),
                batch_size=1,
            ),
        )
        assert len(first_claim) + len(second_claim) == 1
        winner, winner_id = (
            (first, "watchdog-a") if first_claim else (second, "watchdog-b")
        )
        claim = first_claim[0] if first_claim else second_claim[0]
        assert claim.run_id == run.run_id

        assert await winner.redispatch_same_run(candidate=claim, watchdog_id=winner_id, now=NOW)
        async with factory() as session:
            persisted = await session.get(AgentRun, run.run_id)
            assert persisted is not None
            assert persisted.status == AgentRunStatus.QUEUED
            assert persisted.attempt_no == 1
            assert persisted.recovery_owner is None
            outbox = list(
                await session.scalars(select(OutboxEvent).where(OutboxEvent.reference_id == run.run_id))
            )
            events = list(await session.scalars(select(RunEvent).where(RunEvent.run_id == run.run_id)))
            assert len(outbox) == 1
            assert outbox[0].reference_type == "agent_run"
            assert [event.event_type for event in events] == ["run_queued"]

        follow_up = RunWatchdog(
            repository=second,
            policy=RecoveryPolicy(),
            watchdog_id="watchdog-b",
        )
        assert (
            await follow_up.run_once(
                now=NOW,
                recovery_lease_duration=timedelta(seconds=5),
                batch_size=1,
            )
        ).leased == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_watchdog_fails_unrecoverable_checkpoint_and_releases_turn_lock() -> None:
    database_url = os.environ.get("WATCHDOG_TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("WATCHDOG_TEST_DATABASE_URL is required for isolated PostgreSQL tests")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        run = await create_expired_run(factory)
        watchdog = RunWatchdog(
            repository=PostgresWatchdogRepository(
                factory, checkpoint_reader=IncompleteCheckpointReader()
            ),
            policy=RecoveryPolicy(),
            watchdog_id="watchdog-a",
        )

        result = await watchdog.run_once(
            now=NOW,
            recovery_lease_duration=timedelta(seconds=5),
            batch_size=1,
        )

        assert result.failed == 1
        async with factory() as session:
            persisted = await session.get(AgentRun, run.run_id)
            turn = await session.get(ConversationTurn, run.turn_id)
            conversation = await session.get(Conversation, run.conversation_id)
            assert persisted is not None
            assert turn is not None
            assert conversation is not None
            assert persisted.status == AgentRunStatus.FAILED
            assert persisted.error_code == "unrecoverable_checkpoint"
            assert turn.status == TurnStatus.FAILED
            assert turn.terminal_run_id == run.run_id
            assert conversation.active_turn_id is None
            assert not list(
                await session.scalars(select(OutboxEvent).where(OutboxEvent.reference_id == run.run_id))
            )
            assert list(
                await session.scalars(select(RunEvent.event_type).where(RunEvent.run_id == run.run_id))
            ) == ["run_failed"]
    finally:
        await engine.dispose()
