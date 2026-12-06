import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from apps.worker.worker.services.processing_job_runner import ProcessingJobRunner
from packages.schemas.attachment_types import ClaimedProcessingJob, ProcessingStage


def _job() -> ClaimedProcessingJob:
    return ClaimedProcessingJob(
        processing_job_id=uuid4(),
        tenant_id=uuid4(),
        case_id=uuid4(),
        attachment_id=uuid4(),
        source_version_id=uuid4(),
        current_stage=ProcessingStage.MALWARE_SCAN,
        lease_owner="worker-a",
        lease_token=uuid4(),
        lease_expires_at=datetime(2026, 8, 16, 0, 1, tzinfo=UTC),
        version=2,
    )


class _Repository:
    def __init__(self, job: ClaimedProcessingJob) -> None:
        self.job = job
        self.claims = 0
        self.heartbeats = 0
        self.completions = 0
        self.cancelled_count = 0
        self.cancellations = 0
        self.completion_versions: list[int] = []
        self.failed_codes: list[str] = []

    async def claim(self, **_: object) -> ClaimedProcessingJob:
        self.claims += 1
        return self.job

    async def heartbeat(self, **_: object) -> ClaimedProcessingJob:
        self.heartbeats += 1
        return self.job

    async def is_cancel_requested(self, **_: object) -> bool:
        return self.cancellations > 0

    async def complete(self, **_: object) -> bool:
        self.completions += 1
        self.completion_versions.append(_["expected_version"])
        return True

    async def cancelled(self, **_: object) -> bool:
        self.cancelled_count += 1
        return True

    async def retry_pending(self, **_: object) -> bool:
        return True

    async def fail(self, **_: object) -> bool:
        self.failed_codes.append(_["error_code"])
        return True


class _Processor:
    def __init__(self, *, cancel: bool = False) -> None:
        self.cancel = cancel
        self.seen_cancel = False

    async def process(self, job: ClaimedProcessingJob, *, is_cancelled: object) -> str:
        if self.cancel:
            self.seen_cancel = await is_cancelled()  # type: ignore[operator]
        assert job.current_stage is ProcessingStage.MALWARE_SCAN
        return "completed" if not self.seen_cancel else "cancelled"


@pytest.mark.asyncio
async def test_runner_claims_once_and_completes_with_owner_version() -> None:
    repository = _Repository(_job())
    processor = _Processor()
    await ProcessingJobRunner(
        repository=repository,
        processor=processor,
        worker_id="worker-a",
        lease_duration=timedelta(seconds=30),
        heartbeat_interval=timedelta(seconds=10),
        clock=lambda: datetime(2026, 8, 16, tzinfo=UTC),
    ).run(processing_job_id=repository.job.processing_job_id)

    assert repository.claims == 1
    assert repository.completions == 1


@pytest.mark.asyncio
async def test_runner_cancellation_does_not_complete_the_job() -> None:
    repository = _Repository(_job())
    repository.cancellations = 1
    processor = _Processor(cancel=True)
    await ProcessingJobRunner(
        repository=repository,
        processor=processor,
        worker_id="worker-a",
        lease_duration=timedelta(seconds=30),
        heartbeat_interval=timedelta(seconds=10),
        clock=lambda: datetime(2026, 8, 16, tzinfo=UTC),
    ).run(processing_job_id=repository.job.processing_job_id)

    assert processor.seen_cancel is True
    assert repository.completions == 0
    assert repository.cancelled_count == 1


class _SlowProcessor:
    def __init__(self, heartbeat_seen: asyncio.Event) -> None:
        self._heartbeat_seen = heartbeat_seen

    async def process(self, job: ClaimedProcessingJob, *, is_cancelled: object) -> str:
        await self._heartbeat_seen.wait()
        return "completed"


class _HeartbeatRepository(_Repository):
    def __init__(self, job: ClaimedProcessingJob) -> None:
        super().__init__(job)
        self.heartbeat_seen = asyncio.Event()

    async def heartbeat(self, **_: object) -> ClaimedProcessingJob:
        self.heartbeats += 1
        self.job = self.job.model_copy(update={"version": self.job.version + 1})
        self.heartbeat_seen.set()
        return self.job


@pytest.mark.asyncio
async def test_runner_completes_with_the_lease_version_refreshed_by_heartbeat() -> None:
    repository = _HeartbeatRepository(_job())
    await ProcessingJobRunner(
        repository=repository,
        processor=_SlowProcessor(repository.heartbeat_seen),
        worker_id="worker-a",
        lease_duration=timedelta(seconds=30),
        heartbeat_interval=timedelta(milliseconds=1),
        clock=lambda: datetime(2026, 8, 16, tzinfo=UTC),
    ).run(processing_job_id=repository.job.processing_job_id)

    assert repository.heartbeats == 1
    assert repository.completion_versions == [repository.job.version]


class _FailingProcessor:
    async def process(self, job: ClaimedProcessingJob, *, is_cancelled: object) -> str:
        raise RuntimeError("untrusted processor failure")


@pytest.mark.asyncio
async def test_runner_records_a_stable_error_code_for_unhandled_processor_failures() -> None:
    repository = _Repository(_job())
    await ProcessingJobRunner(
        repository=repository,
        processor=_FailingProcessor(),
        worker_id="worker-a",
        lease_duration=timedelta(seconds=30),
        heartbeat_interval=timedelta(seconds=10),
        clock=lambda: datetime(2026, 8, 16, tzinfo=UTC),
    ).run(processing_job_id=repository.job.processing_job_id)

    assert repository.failed_codes == ["processing_unhandled_exception"]
