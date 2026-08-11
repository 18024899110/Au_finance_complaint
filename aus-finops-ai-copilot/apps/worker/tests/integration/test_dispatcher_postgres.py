"""PostgreSQL integration coverage for transactional Outbox dispatch."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from app.models.runtime import OutboxEvent
from app.models.tenant import Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from worker.dispatchers.outbox_dispatcher import OutboxDispatcher

from packages.schemas.runtime_types import OutboxStatus
from tests.integration.test_audit_immutability import _database_url
from tests.integration.test_audit_immutability import (
    migrated_database as audit_migrated_database,
)

pytestmark = [pytest.mark.integration, pytest.mark.postgres]


@pytest.fixture(name="migrated_database")
def _migrated_database_fixture() -> None:
    yield from audit_migrated_database.__wrapped__()


@dataclass
class RecordingSender:
    calls: list[tuple[str, dict[str, str], str, str]] = field(default_factory=list)
    error: Exception | None = None

    def send_task(
        self, name: str, *, kwargs: dict[str, str], queue: str, task_id: str
    ) -> object:
        if self.error is not None:
            raise self.error
        self.calls.append((name, kwargs, queue, task_id))
        return object()


async def _create_event(
    session: AsyncSession,
    *,
    now: datetime,
    event_type: str = "agent.run.requested",
) -> tuple[UUID, UUID]:
    tenant_id, run_id = uuid4(), uuid4()
    session.add(Tenant(tenant_id=tenant_id, name=f"dispatcher-{tenant_id}"))
    await session.flush()
    event = OutboxEvent(
        tenant_id=tenant_id,
        aggregate_type="agent_run",
        aggregate_id=run_id,
        event_type=event_type,
        reference_type="agent_run",
        reference_id=run_id,
        routing_key="agent_interactive",
        idempotency_key=f"{event_type}:{run_id}",
        available_at=now - timedelta(seconds=1),
        status=OutboxStatus.PENDING.value,
    )
    session.add(event)
    await session.flush()
    return event.outbox_event_id, run_id


async def _get_event(session: AsyncSession, event_id: UUID) -> OutboxEvent:
    event = await session.scalar(
        select(OutboxEvent).where(OutboxEvent.outbox_event_id == event_id)
    )
    assert event is not None
    return event


def test_dispatcher_sends_only_run_id_with_a_deterministic_task_id(
    migrated_database: None,
) -> None:
    async def scenario() -> None:
        now = datetime.now(UTC)
        engine = create_async_engine(_database_url())
        sender = RecordingSender()
        try:
            async with AsyncSession(engine) as session, session.begin():
                event_id, run_id = await _create_event(session, now=now)

            dispatcher = OutboxDispatcher(
                session_factory=lambda: AsyncSession(engine, expire_on_commit=False),
                sender=sender,
                dispatcher_id="dispatcher-a",
                batch_size=1,
                lease_seconds=30,
                retry_delay_seconds=5,
            )
            assert await dispatcher.dispatch_once(now=now) == 1
            assert sender.calls == [
                (
                    "worker.tasks.agent.execute_run",
                    {"run_id": str(run_id)},
                    "agent_interactive",
                    str(event_id),
                )
            ]

            async with AsyncSession(engine) as session:
                event = await _get_event(session, event_id)
                assert event.status == OutboxStatus.DISPATCHED.value
                assert event.dispatch_attempts == 1
                assert event.lease_owner is None
                assert event.lease_expires_at is None
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_dispatcher_reschedules_a_broker_failure_without_storing_exception_text(
    migrated_database: None,
) -> None:
    async def scenario() -> None:
        now = datetime.now(UTC)
        engine = create_async_engine(_database_url())
        sender = RecordingSender(error=RuntimeError("broker password=not-for-storage"))
        try:
            async with AsyncSession(engine) as session, session.begin():
                event_id, _ = await _create_event(session, now=now)

            dispatcher = OutboxDispatcher(
                session_factory=lambda: AsyncSession(engine, expire_on_commit=False),
                sender=sender,
                dispatcher_id="dispatcher-a",
                batch_size=1,
                lease_seconds=30,
                retry_delay_seconds=5,
            )
            assert await dispatcher.dispatch_once(now=now) == 0

            async with AsyncSession(engine) as session:
                event = await _get_event(session, event_id)
                assert event.status == OutboxStatus.PENDING.value
                assert event.dispatch_attempts == 1
                assert event.available_at == now + timedelta(seconds=5)
                assert event.last_error_code == "broker_send_failed"
                assert "password" not in (event.last_error_code or "")
                assert event.lease_owner is None
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_dispatcher_dead_letters_unknown_events_without_sending_them(
    migrated_database: None,
) -> None:
    async def scenario() -> None:
        now = datetime.now(UTC)
        engine = create_async_engine(_database_url())
        sender = RecordingSender()
        try:
            async with AsyncSession(engine) as session, session.begin():
                event_id, _ = await _create_event(session, now=now, event_type="unsupported.event")

            dispatcher = OutboxDispatcher(
                session_factory=lambda: AsyncSession(engine, expire_on_commit=False),
                sender=sender,
                dispatcher_id="dispatcher-a",
                batch_size=1,
                lease_seconds=30,
                retry_delay_seconds=5,
            )
            assert await dispatcher.dispatch_once(now=now) == 0
            assert sender.calls == []

            async with AsyncSession(engine) as session:
                event = await _get_event(session, event_id)
                assert event.status == OutboxStatus.DEAD_LETTER.value
                assert event.last_error_code == "unsupported_outbox_event_type"
                assert event.lease_owner is None
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_expired_lease_reuses_the_outbox_id_after_a_send_before_status_crash(
    migrated_database: None,
) -> None:
    async def scenario() -> None:
        now = datetime.now(UTC)
        engine = create_async_engine(_database_url())
        sender = RecordingSender()
        try:
            async with AsyncSession(engine) as session, session.begin():
                event_id, run_id = await _create_event(session, now=now)
                event = await _get_event(session, event_id)
                event.status = OutboxStatus.LEASED.value
                event.lease_owner = "crashed-dispatcher"
                event.lease_expires_at = now - timedelta(seconds=1)
                event.dispatch_attempts = 1

            dispatcher = OutboxDispatcher(
                session_factory=lambda: AsyncSession(engine, expire_on_commit=False),
                sender=sender,
                dispatcher_id="recovery-dispatcher",
                batch_size=1,
                lease_seconds=30,
                retry_delay_seconds=5,
            )
            assert await dispatcher.dispatch_once(now=now) == 1
            assert sender.calls == [
                (
                    "worker.tasks.agent.execute_run",
                    {"run_id": str(run_id)},
                    "agent_interactive",
                    str(event_id),
                )
            ]

            async with AsyncSession(engine) as session:
                event = await _get_event(session, event_id)
                assert event.status == OutboxStatus.DISPATCHED.value
                assert event.dispatch_attempts == 2
        finally:
            await engine.dispose()

    asyncio.run(scenario())
