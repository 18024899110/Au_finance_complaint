"""Dispatch committed Outbox events without treating Celery as business truth."""

from __future__ import annotations

import asyncio
import signal
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Protocol
from uuid import UUID

import structlog
from app.repositories.outbox_repository import OutboxRepository
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from worker.runtime_config import OutboxDispatcherConfig

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class DispatchRoute:
    task_name: str
    queue_name: str
    payload_key: str


DISPATCH_ROUTES: Final = {
    "agent.run.requested": DispatchRoute(
        task_name="worker.tasks.agent.execute_run",
        queue_name="agent_interactive",
        payload_key="run_id",
    )
}


class CelerySender(Protocol):
    def send_task(
        self, name: str, *, kwargs: dict[str, str], queue: str, task_id: str
    ) -> object: ...


@dataclass(frozen=True, slots=True)
class LeasedOutboxEvent:
    outbox_event_id: UUID
    event_type: str
    reference_id: UUID
    version: int


class OutboxDispatcher:
    """Lease, send, then mark events while allowing send-before-status crashes."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        sender: CelerySender,
        dispatcher_id: str,
        batch_size: int,
        lease_seconds: int,
        retry_delay_seconds: int,
    ) -> None:
        self.session_factory = session_factory
        self.sender = sender
        self.dispatcher_id = dispatcher_id
        self.batch_size = batch_size
        self.lease_seconds = lease_seconds
        self.retry_delay_seconds = retry_delay_seconds

    async def dispatch_once(self, *, now: datetime | None = None) -> int:
        dispatch_time = now or datetime.now(UTC)
        events = await self._lease_batch(now=dispatch_time)
        dispatched = 0
        for event in events:
            route = DISPATCH_ROUTES.get(event.event_type)
            if route is None:
                await self._dead_letter_unknown_event(event)
                continue
            try:
                self.sender.send_task(
                    route.task_name,
                    kwargs={route.payload_key: str(event.reference_id)},
                    queue=route.queue_name,
                    task_id=str(event.outbox_event_id),
                )
            except Exception:
                await self._reschedule_broker_failure(event, dispatch_time)
                continue
            if await self._mark_dispatched(event, dispatch_time):
                dispatched += 1
        return dispatched

    async def _lease_batch(self, *, now: datetime) -> tuple[LeasedOutboxEvent, ...]:
        async with self.session_factory() as session, session.begin():
            repository = OutboxRepository(session)
            events = await repository.lease_batch(
                dispatcher_id=self.dispatcher_id,
                now=now,
                lease_until=now + timedelta(seconds=self.lease_seconds),
                batch_size=self.batch_size,
            )
            return tuple(
                LeasedOutboxEvent(
                    outbox_event_id=event.outbox_event_id,
                    event_type=event.event_type,
                    reference_id=event.reference_id,
                    version=event.version,
                )
                for event in events
            )

    async def _mark_dispatched(self, event: LeasedOutboxEvent, now: datetime) -> bool:
        async with self.session_factory() as session, session.begin():
            return await OutboxRepository(session).mark_dispatched(
                event_id=event.outbox_event_id,
                dispatcher_id=self.dispatcher_id,
                expected_version=event.version,
                now=now,
            )

    async def _reschedule_broker_failure(self, event: LeasedOutboxEvent, now: datetime) -> None:
        async with self.session_factory() as session, session.begin():
            await OutboxRepository(session).reschedule_after_broker_failure(
                event_id=event.outbox_event_id,
                dispatcher_id=self.dispatcher_id,
                expected_version=event.version,
                available_at=now + timedelta(seconds=self.retry_delay_seconds),
            )

    async def _dead_letter_unknown_event(self, event: LeasedOutboxEvent) -> None:
        async with self.session_factory() as session, session.begin():
            await OutboxRepository(session).dead_letter_unknown_event(
                event_id=event.outbox_event_id,
                dispatcher_id=self.dispatcher_id,
                expected_version=event.version,
            )


async def run_until_stopped(
    *, dispatcher: OutboxDispatcher, poll_seconds: int, stop_event: asyncio.Event
) -> None:
    """Run bounded cycles and stop between them after a process termination signal."""
    while not stop_event.is_set():
        dispatched = await dispatcher.dispatch_once()
        logger.info("outbox_dispatch_cycle", dispatched_count=dispatched)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
        except TimeoutError:
            continue


async def _run() -> None:
    import os

    from worker.celery_app import celery_app

    database_url = os.environ["DATABASE_URL"].replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    config = OutboxDispatcherConfig.from_environment()
    dispatcher = OutboxDispatcher(
        session_factory=factory,
        sender=celery_app,
        dispatcher_id=config.dispatcher_id,
        batch_size=config.batch_size,
        lease_seconds=config.lease_seconds,
        retry_delay_seconds=config.retry_delay_seconds,
    )
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for termination_signal in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(termination_signal, stop_event.set)
        except NotImplementedError:
            signal.signal(
                termination_signal,
                lambda _signal_number, _frame: loop.call_soon_threadsafe(stop_event.set),
            )
    try:
        await run_until_stopped(
            dispatcher=dispatcher,
            poll_seconds=config.poll_seconds,
            stop_event=stop_event,
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_run())
