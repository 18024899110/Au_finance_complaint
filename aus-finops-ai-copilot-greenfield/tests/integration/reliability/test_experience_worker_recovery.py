from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from apps.worker.worker.experience.rescan_worker import (
    ExperienceRescanWorker,
    ExperienceRescanWorkerConfig,
)
from packages.schemas.experience import ClaimedExperienceRescanJob

NOW = datetime(2026, 8, 24, tzinfo=UTC)


class _UnclaimableRepository:
    async def claim(self, **_: object) -> None:
        return None


class _MustNotRunProcessor:
    async def assess(self, **_: object) -> object:
        raise AssertionError("a duplicate or unclaimable delivery must not process experience data")


@pytest.mark.asyncio
async def test_duplicate_rescan_delivery_without_a_lease_does_not_process_or_mutate() -> None:
    worker = ExperienceRescanWorker(
        repository=_UnclaimableRepository(),
        processor=_MustNotRunProcessor(),
        worker_id="rescan-worker-a",
        config=ExperienceRescanWorkerConfig(
            lease_duration=timedelta(seconds=30), heartbeat_interval=timedelta(seconds=1)
        ),
        clock=lambda: NOW,
    )

    await worker.run(rescan_job_id=uuid4())


def test_claimed_rescan_job_lease_is_explicit_and_time_bounded() -> None:
    job = ClaimedExperienceRescanJob(
        rescan_job_id=uuid4(),
        tenant_id=uuid4(),
        version_id=uuid4(),
        policy_version_id=uuid4(),
        trigger_type="periodic",
        lease_owner="rescan-worker-a",
        lease_token=uuid4(),
        lease_expires_at=NOW + timedelta(seconds=30),
        attempt_no=1,
        version=2,
    )

    assert job.lease_expires_at > NOW
    assert job.lease_owner == "rescan-worker-a"
