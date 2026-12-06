"""Bounded export-watchdog orchestration."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from apps.worker.worker.export.watchdog import ExportWatchdog


class _Repository:
    def __init__(self) -> None:
        self.job_ids = (uuid4(), uuid4())
        self.recovered: list[tuple] = []

    async def list_expired(self, *, now, batch_size):
        assert now.tzinfo is UTC and batch_size == 2
        return self.job_ids

    async def recover_expired(self, *, export_job_id, watchdog_id, now, max_attempts):
        self.recovered.append((export_job_id, watchdog_id, now, max_attempts))
        return export_job_id == self.job_ids[0]


@pytest.mark.asyncio
async def test_watchdog_recovers_only_jobs_that_win_the_database_compare_and_swap() -> None:
    repository = _Repository()
    now = datetime(2026, 8, 17, tzinfo=UTC)
    result = await ExportWatchdog(
        repository=repository,
        watchdog_id="export-watchdog",
        batch_size=2,
        max_attempts=3,
        clock=lambda: now,
    ).scan_once()

    assert result.examined == 2
    assert result.recovered == 1
    assert [entry[0] for entry in repository.recovered] == list(repository.job_ids)
