from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from apps.worker.worker.policy.watchdog import OfficialSyncWatchdog


class _Repository:
    def __init__(self) -> None:
        self.job_ids = (uuid4(), uuid4())
        self.recovered: list[UUID] = []

    async def list_expired_retryable(self, **_: object) -> tuple[UUID, ...]:
        return self.job_ids

    async def recover_expired(self, *, sync_job_id: UUID, **_: object) -> bool:
        self.recovered.append(sync_job_id)
        return sync_job_id == self.job_ids[0]


@pytest.mark.asyncio
async def test_watchdog_requeues_only_jobs_recovered_atomically_with_their_same_job_id() -> None:
    repository = _Repository()

    result = await OfficialSyncWatchdog(
        repository=repository,
        worker_id="official-sync-watchdog",
        batch_size=5,
        clock=lambda: datetime(2026, 8, 17, tzinfo=UTC),
    ).scan_once()

    assert result.examined == 2
    assert result.requeued == 1
    assert repository.recovered == list(repository.job_ids)
