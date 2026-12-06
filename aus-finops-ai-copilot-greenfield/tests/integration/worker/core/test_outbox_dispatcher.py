from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from apps.worker.worker.dispatchers.outbox_dispatcher import (
    CeleryTaskPublisher,
    DispatchSendError,
    LeasedOutboxEvent,
    OutboxDispatcher,
)
from apps.worker.worker.runtime_config import OutboxDispatcherConfig


class FakeOutbox:
    def __init__(self, events: list[LeasedOutboxEvent]) -> None:
        self.events = events
        self.lease_calls: list[dict[str, object]] = []
        self.dispatched: list[dict[str, object]] = []
        self.rescheduled: list[dict[str, object]] = []
        self.dead_lettered: list[dict[str, object]] = []

    async def lease_batch(self, **kwargs: object) -> list[LeasedOutboxEvent]:
        self.lease_calls.append(kwargs)
        return self.events

    async def mark_dispatched(self, **kwargs: object) -> bool:
        self.dispatched.append(kwargs)
        return True

    async def reschedule(self, **kwargs: object) -> bool:
        self.rescheduled.append(kwargs)
        return True

    async def dead_letter(self, **kwargs: object) -> bool:
        self.dead_lettered.append(kwargs)
        return True


class FakePublisher:
    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure
        self.calls: list[dict[str, object]] = []

    async def send_task(self, **kwargs: object) -> None:
        self.calls.append(kwargs)
        if self.failure:
            raise self.failure


class FakeCelerySender:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str], str, str]] = []

    def send_task(
        self, task_name: str, *, kwargs: dict[str, str], queue: str, task_id: str
    ) -> object:
        self.calls.append((task_name, kwargs, queue, task_id))
        return object()


NOW = datetime(2026, 8, 16, tzinfo=UTC)


def event(*, event_type: str = "agent.run.requested", reference_type: str = "agent_run") -> LeasedOutboxEvent:
    return LeasedOutboxEvent(
        outbox_event_id=uuid4(),
        event_type=event_type,
        reference_type=reference_type,
        reference_id=uuid4(),
        version=7,
    )


def dispatcher(outbox: FakeOutbox, publisher: FakePublisher) -> OutboxDispatcher:
    return OutboxDispatcher(
        outbox=outbox,
        publisher=publisher,
        dispatcher_id="dispatcher-test",
        config=OutboxDispatcherConfig(batch_size=3, lease_duration=timedelta(seconds=1)),
        clock=lambda: NOW,
    )


@pytest.mark.asyncio
async def test_dispatcher_leases_then_sends_only_the_run_id() -> None:
    source = event()
    outbox = FakeOutbox([source])
    publisher = FakePublisher()

    result = await dispatcher(outbox, publisher).dispatch_once()

    assert result.dispatched == 1
    assert outbox.lease_calls == [
        {
            "dispatcher_id": "dispatcher-test",
            "now": NOW,
            "lease_until": NOW + timedelta(seconds=1),
            "batch_size": 3,
        }
    ]
    assert publisher.calls == [
        {
            "task_name": "worker.tasks.agent.execute_run",
            "kwargs": {"run_id": str(source.reference_id)},
            "queue_name": "agent_interactive",
            "task_id": str(source.outbox_event_id),
        }
    ]
    assert outbox.dispatched[0]["expected_version"] == source.version


@pytest.mark.asyncio
async def test_celery_publisher_passes_only_the_prepared_delivery_contract() -> None:
    sender = FakeCelerySender()

    await CeleryTaskPublisher(sender).send_task(
        task_name="worker.tasks.agent.execute_run",
        kwargs={"run_id": "run-1"},
        queue_name="agent_interactive",
        task_id="outbox-1",
    )

    assert sender.calls == [
        (
            "worker.tasks.agent.execute_run",
            {"run_id": "run-1"},
            "agent_interactive",
            "outbox-1",
        )
    ]


@pytest.mark.asyncio
async def test_broker_failure_is_rescheduled_with_a_redacted_code() -> None:
    source = event()
    outbox = FakeOutbox([source])

    result = await dispatcher(
        outbox, FakePublisher(DispatchSendError("broker_unavailable", retryable=True))
    ).dispatch_once()

    assert result.rescheduled == 1
    assert outbox.rescheduled[0]["error_code"] == "broker_unavailable"


@pytest.mark.asyncio
async def test_unknown_route_is_dead_lettered_without_queue_delivery() -> None:
    outbox = FakeOutbox([event(event_type="unsupported.event")])
    publisher = FakePublisher()

    result = await dispatcher(outbox, publisher).dispatch_once()

    assert result.dead_lettered == 1
    assert publisher.calls == []
    assert outbox.dead_lettered[0]["error_code"] == "unknown_outbox_route"


@pytest.mark.asyncio
async def test_invalid_reference_never_reaches_the_worker() -> None:
    outbox = FakeOutbox([event(reference_type="case")])
    publisher = FakePublisher()

    result = await dispatcher(outbox, publisher).dispatch_once()

    assert result.dead_lettered == 1
    assert publisher.calls == []
    assert outbox.dead_lettered[0]["error_code"] == "invalid_outbox_reference"


@pytest.mark.asyncio
async def test_post_send_cas_loss_is_safe_for_at_least_once_delivery() -> None:
    source = event()
    outbox = FakeOutbox([source])

    async def cas_loss(**kwargs: object) -> bool:
        outbox.dispatched.append(kwargs)
        return False

    outbox.mark_dispatched = cas_loss  # type: ignore[method-assign]
    result = await dispatcher(outbox, FakePublisher()).dispatch_once()

    assert result.lease_lost_after_send == 1
    assert len(outbox.dispatched) == 1


@pytest.mark.asyncio
async def test_dispatcher_sends_only_the_official_sync_job_id() -> None:
    source = event(
        event_type="official.source.sync.requested",
        reference_type="official_source_sync_job",
    )
    outbox = FakeOutbox([source])
    publisher = FakePublisher()

    result = await dispatcher(outbox, publisher).dispatch_once()

    assert result.dispatched == 1
    assert publisher.calls == [
        {
            "task_name": "worker.tasks.official_policy_sync.sync_source",
            "kwargs": {"sync_job_id": str(source.reference_id)},
            "queue_name": "official_policy_sync",
            "task_id": str(source.outbox_event_id),
        }
    ]


@pytest.mark.asyncio
async def test_dispatcher_sends_only_the_export_job_id() -> None:
    source = event(event_type="draft.export.requested", reference_type="export_job")
    outbox = FakeOutbox([source])
    publisher = FakePublisher()

    result = await dispatcher(outbox, publisher).dispatch_once()

    assert result.dispatched == 1
    assert publisher.calls == [
        {
            "task_name": "worker.tasks.export.render_export",
            "kwargs": {"export_job_id": str(source.reference_id)},
            "queue_name": "export_render",
            "task_id": str(source.outbox_event_id),
        }
    ]
