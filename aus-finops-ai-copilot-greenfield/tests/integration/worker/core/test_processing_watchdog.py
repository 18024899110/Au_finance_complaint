from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from apps.worker.worker.services.processing_watchdog import ProcessingWatchdog


class _Repository:
    def __init__(self) -> None:
        self.job_ids = (uuid4(), uuid4())
        self.recovered: list[UUID] = []

    async def list_expired_retryable(self, **_: object) -> tuple[UUID, ...]:
        return self.job_ids

    async def recover_expired(self, *, processing_job_id: UUID, **_: object) -> bool:
        self.recovered.append(processing_job_id)
        return processing_job_id == self.job_ids[0]


@pytest.mark.asyncio
async def test_watchdog_requeues_only_jobs_it_recovers_with_an_outbox_transaction() -> None:
    repository = _Repository()
    result = await ProcessingWatchdog(
        repository=repository,
        worker_id="attachment-watchdog",
        batch_size=5,
        clock=lambda: datetime(2026, 8, 16, tzinfo=UTC),
    ).scan_once()

    assert result.examined == 2
    assert result.requeued == 1
    assert repository.recovered == list(repository.job_ids)
