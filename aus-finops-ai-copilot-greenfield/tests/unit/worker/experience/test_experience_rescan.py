from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from apps.worker.worker.experience.rescan_scheduler import ExperienceRescanScheduler
from apps.worker.worker.experience.rescan_worker import (
    ExperienceRescanWorker,
    ExperienceRescanWorkerConfig,
)
from packages.schemas.experience import (
    ClaimedExperienceRescanJob,
    ExperienceRescanAssessmentResult,
    PrivacyRiskLevel,
)

NOW = datetime(2026, 8, 24, tzinfo=UTC)


def _lease() -> ClaimedExperienceRescanJob:
    return ClaimedExperienceRescanJob(
        rescan_job_id=uuid4(), tenant_id=uuid4(), version_id=uuid4(), policy_version_id=uuid4(),
        trigger_type="periodic", lease_owner="worker", lease_token=uuid4(),
        lease_expires_at=NOW + timedelta(seconds=30), attempt_no=1, version=2,
    )


class _Repository:
    def __init__(self, lease: ClaimedExperienceRescanJob | None) -> None:
        self.lease = lease
        self.completed = 0
        self.failed: list[str] = []

    async def claim(self, **_: object):
        return self.lease

    async def heartbeat(self, *, lease, **_: object):
        return lease

    async def complete(self, **_: object):
        self.completed += 1
        return True

    async def fail(self, *, error_code, **_: object):
        self.failed.append(error_code)
        return True


class _Processor:
    async def assess(self, **_: object) -> ExperienceRescanAssessmentResult:
        return ExperienceRescanAssessmentResult(
            prior_policy_hash="a" * 64, new_policy_hash="b" * 64,
            risk_level=PrivacyRiskLevel.LOW, publishable=True, reason_codes=("clear",),
        )


class _FailingProcessor:
    async def assess(self, **_: object) -> ExperienceRescanAssessmentResult:
        raise RuntimeError("detector unavailable")


@pytest.mark.asyncio
async def test_worker_completes_only_claimed_rescan() -> None:
    repository = _Repository(_lease())
    await ExperienceRescanWorker(
        repository=repository, processor=_Processor(), worker_id="worker",
        config=ExperienceRescanWorkerConfig(timedelta(seconds=30), timedelta(seconds=1)), clock=lambda: NOW,
    ).run(rescan_job_id=uuid4())
    assert repository.completed == 1
    assert repository.failed == []


@pytest.mark.asyncio
async def test_processor_failure_is_durably_failed() -> None:
    repository = _Repository(_lease())
    await ExperienceRescanWorker(
        repository=repository, processor=_FailingProcessor(), worker_id="worker",
        config=ExperienceRescanWorkerConfig(timedelta(seconds=30), timedelta(seconds=1)), clock=lambda: NOW,
    ).run(rescan_job_id=uuid4())
    assert repository.completed == 0
    assert repository.failed == ["privacy_rescan_processor_failed"]


class _SchedulerRepository:
    async def recover_expired(self, **_: object):
        return (uuid4(),)

    async def dispatch_due(self, **_: object):
        return (uuid4(), uuid4())


@pytest.mark.asyncio
async def test_scheduler_recovers_before_dispatching_due_jobs() -> None:
    result = await ExperienceRescanScheduler(
        repository=_SchedulerRepository(), batch_size=3, clock=lambda: NOW
    ).run_once()
    assert result.recovered == 1
    assert result.dispatched == 2
