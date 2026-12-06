from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from apps.worker.worker.dispatchers.outbox_dispatcher import OutboxDispatcher
from apps.worker.worker.runtime_config import OutboxDispatcherConfig
from packages.runtime.outbox import LeasedOutboxEvent


class _Outbox:
    async def lease_batch(self, **_: object) -> list[LeasedOutboxEvent]:
        return [
            LeasedOutboxEvent(
                outbox_event_id=uuid4(),
                event_type="attachment.processing.requested",
                reference_type="attachment_processing_job",
                reference_id=uuid4(),
                version=2,
            )
        ]

    async def mark_dispatched(self, **_: object) -> bool:
        return True

    async def reschedule(self, **_: object) -> bool:
        return True

    async def dead_letter(self, **_: object) -> bool:
        return True


class _Publisher:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def send_task(self, **kwargs: object) -> None:
        self.calls.append(kwargs)


@pytest.mark.asyncio
async def test_attachment_dispatch_contains_only_processing_job_id() -> None:
    publisher = _Publisher()
    result = await OutboxDispatcher(
        outbox=_Outbox(),
        publisher=publisher,
        dispatcher_id="dispatcher-test",
        config=OutboxDispatcherConfig(batch_size=1, lease_duration=timedelta(seconds=1)),
        clock=lambda: datetime(2026, 8, 16, tzinfo=UTC),
    ).dispatch_once()

    assert result.dispatched == 1
    assert publisher.calls[0]["task_name"] == "worker.tasks.attachment_processing.process_attachment"
    assert publisher.calls[0]["queue_name"] == "attachment_processing"
    assert set(publisher.calls[0]["kwargs"]) == {"processing_job_id"}


@pytest.mark.asyncio
async def test_search_index_dispatch_contains_only_job_id() -> None:
    event = LeasedOutboxEvent(
        outbox_event_id=uuid4(),
        event_type="search.index.requested",
        reference_type="search_index_job",
        reference_id=uuid4(),
        version=2,
    )

    class _SearchIndexOutbox(_Outbox):
        async def lease_batch(self, **_: object) -> list[LeasedOutboxEvent]:
            return [event]

    publisher = _Publisher()
    result = await OutboxDispatcher(
        outbox=_SearchIndexOutbox(),
        publisher=publisher,
        dispatcher_id="dispatcher-test",
        config=OutboxDispatcherConfig(batch_size=1, lease_duration=timedelta(seconds=1)),
        clock=lambda: datetime(2026, 8, 16, tzinfo=UTC),
    ).dispatch_once()

    assert result.dispatched == 1
    assert publisher.calls[0]["task_name"] == "milvus_worker.tasks.process_index_job"
    assert publisher.calls[0]["queue_name"] == "milvus_indexing"
    assert set(publisher.calls[0]["kwargs"]) == {"job_id"}
