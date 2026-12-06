import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from apps.worker.worker.policy.sync_runner import (
    OfficialSyncLease,
    OfficialSyncProcessingOutcome,
    OfficialSyncProcessingResult,
    OfficialSyncRunner,
    OfficialSyncRunnerConfig,
)
from apps.worker.worker.policy.tasks import (
    OfficialSyncNotConfigured,
    configure_official_sync_runner,
    sync_source,
)
from packages.policy_sources.contracts import (
    ApprovedOfficialSource,
    ConditionalFetchHeaders,
    OfficialFetchLimits,
    OfficialFetchResult,
)

NOW = datetime(2026, 8, 17, tzinfo=UTC)


def _lease(*, attempt_number: int = 1, version: int = 2) -> OfficialSyncLease:
    return OfficialSyncLease(
        sync_job_id=uuid4(),
        source_id=uuid4(),
        source_config_version="allowlist-version-1",
        lease_owner="official-sync-worker",
        lease_token=uuid4(),
        lease_expires_at=NOW + timedelta(minutes=1),
        attempt_number=attempt_number,
        version=version,
    )


def _source(lease: OfficialSyncLease) -> ApprovedOfficialSource:
    return ApprovedOfficialSource(
        source_id=lease.source_id,
        config_version=lease.source_config_version,
        https_origin="https://www.asic.gov.au",
        path_prefixes=("/policy",),
        entrypoint_url="https://www.asic.gov.au/policy/current.pdf",
        expected_content_types=("application/pdf",),
    )


def _fetch(*, not_modified: bool = False) -> OfficialFetchResult:
    return OfficialFetchResult(
        final_url="https://www.asic.gov.au/policy/current.pdf",
        status_code=304 if not_modified else 200,
        content_type="application/pdf",
        body_stream_ref=None if not_modified else uuid4(),
        not_modified=not_modified,
        content_length=None if not_modified else 10,
    )


def _config(*, retries: int = 2, heartbeat: timedelta = timedelta(seconds=10)) -> OfficialSyncRunnerConfig:
    return OfficialSyncRunnerConfig(
        lease_duration=timedelta(seconds=30),
        heartbeat_interval=heartbeat,
        max_transient_retries=retries,
        fetch_limits=OfficialFetchLimits(
            maximum_bytes=1024,
            connect_timeout_ms=100,
            total_timeout_ms=200,
            maximum_redirects=1,
        ),
    )


class _Repository:
    def __init__(self, lease: OfficialSyncLease) -> None:
        self.lease = lease
        self.approved = True
        self.claim_calls: list[dict[str, object]] = []
        self.load_calls = 0
        self.heartbeat_calls = 0
        self.not_modified = 0
        self.processed_versions: list[int] = []
        self.cancelled_calls = 0
        self.retries: list[str] = []
        self.failed: list[str] = []

    async def claim(self, **kwargs: object) -> OfficialSyncLease:
        self.claim_calls.append(kwargs)
        return self.lease

    async def load_approved_source(self, **_: object) -> ApprovedOfficialSource | None:
        self.load_calls += 1
        return _source(self.lease) if self.approved else None

    async def conditional_headers(self, **_: object) -> ConditionalFetchHeaders:
        return ConditionalFetchHeaders()

    async def is_cancel_requested(self, **_: object) -> bool:
        return False

    async def heartbeat(self, **_: object) -> OfficialSyncLease:
        self.heartbeat_calls += 1
        self.lease = OfficialSyncLease(**{**self.lease.__dict__, "version": self.lease.version + 1})
        return self.lease

    async def complete_not_modified(self, **_: object) -> bool:
        self.not_modified += 1
        return True

    async def complete_processed(self, **kwargs: object) -> bool:
        lease = kwargs["lease"]
        assert isinstance(lease, OfficialSyncLease)
        self.processed_versions.append(lease.version)
        return True

    async def cancelled(self, **_: object) -> bool:
        self.cancelled_calls += 1
        return True

    async def retry_pending(self, **kwargs: object) -> bool:
        self.retries.append(str(kwargs["error_code"]))
        return True

    async def fail(self, **kwargs: object) -> bool:
        self.failed.append(str(kwargs["error_code"]))
        return True


class _Provider:
    def __init__(self, fetched: OfficialFetchResult | Exception) -> None:
        self.fetched = fetched
        self.calls = 0

    async def fetch(self, **_: object) -> OfficialFetchResult:
        self.calls += 1
        if isinstance(self.fetched, Exception):
            raise self.fetched
        return self.fetched


class _Ingestion:
    def __init__(self, outcome: OfficialSyncProcessingResult) -> None:
        self.outcome = outcome
        self.calls = 0
        self.discarded: list[UUID] = []

    async def process_fetched(self, **_: object) -> OfficialSyncProcessingResult:
        self.calls += 1
        return self.outcome

    async def discard_fetched(self, *, fetched: OfficialFetchResult) -> None:
        assert fetched.body_stream_ref is not None
        self.discarded.append(fetched.body_stream_ref)


def _runner(
    repository: _Repository,
    provider: _Provider,
    ingestion: _Ingestion,
    *,
    config: OfficialSyncRunnerConfig | None = None,
) -> OfficialSyncRunner:
    return OfficialSyncRunner(
        repository=repository,
        provider=provider,
        ingestion=ingestion,
        worker_id="official-sync-worker",
        config=config or _config(),
        clock=lambda: NOW,
    )


@pytest.mark.asyncio
async def test_runner_claims_by_job_id_and_completes_processed_content_with_lease_version() -> None:
    repository = _Repository(_lease())
    provider = _Provider(_fetch())
    ingestion = _Ingestion(
        OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.COMPLETED, content_hash="a" * 64)
    )

    await _runner(repository, provider, ingestion).run(sync_job_id=repository.lease.sync_job_id)

    assert repository.claim_calls[0]["sync_job_id"] == repository.lease.sync_job_id
    assert provider.calls == 1
    assert ingestion.calls == 1
    assert repository.processed_versions == [2]


@pytest.mark.asyncio
async def test_not_modified_writes_receipt_path_without_document_processing() -> None:
    repository = _Repository(_lease())
    provider = _Provider(_fetch(not_modified=True))
    ingestion = _Ingestion(
        OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.COMPLETED, content_hash="a" * 64)
    )

    await _runner(repository, provider, ingestion).run(sync_job_id=repository.lease.sync_job_id)

    assert repository.not_modified == 1
    assert ingestion.calls == 0


@pytest.mark.asyncio
async def test_stale_source_after_fetch_discards_quarantine_content_and_fails_closed() -> None:
    repository = _Repository(_lease())
    provider = _Provider(_fetch())
    ingestion = _Ingestion(
        OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.COMPLETED, content_hash="a" * 64)
    )

    async def stale_after_first_load(**_: object) -> ApprovedOfficialSource | None:
        repository.load_calls += 1
        return _source(repository.lease) if repository.load_calls == 1 else None

    repository.load_approved_source = stale_after_first_load  # type: ignore[method-assign]
    await _runner(repository, provider, ingestion).run(sync_job_id=repository.lease.sync_job_id)

    assert ingestion.calls == 0
    assert len(ingestion.discarded) == 1
    assert repository.failed == ["official_source_configuration_stale"]


@pytest.mark.asyncio
async def test_fetch_failure_respects_the_approved_retry_budget() -> None:
    repository = _Repository(_lease(attempt_number=3))
    ingestion = _Ingestion(
        OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.COMPLETED, content_hash="a" * 64)
    )

    await _runner(repository, _Provider(RuntimeError("network")), ingestion, config=_config(retries=2)).run(
        sync_job_id=repository.lease.sync_job_id
    )

    assert repository.retries == []
    assert repository.failed == ["official_sync_retry_budget_exhausted"]


@pytest.mark.asyncio
async def test_ingestion_cancellation_marks_the_sync_job_cancelled() -> None:
    repository = _Repository(_lease())
    ingestion = _Ingestion(OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.CANCELLED))

    await _runner(repository, _Provider(_fetch()), ingestion).run(
        sync_job_id=repository.lease.sync_job_id
    )

    assert repository.cancelled_calls == 1
    assert repository.processed_versions == []
    assert repository.retries == []
    assert repository.failed == []


class _SlowIngestion(_Ingestion):
    def __init__(self, heartbeat_seen: asyncio.Event) -> None:
        super().__init__(
            OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.COMPLETED, content_hash="a" * 64)
        )
        self._heartbeat_seen = heartbeat_seen

    async def process_fetched(self, **_: object) -> OfficialSyncProcessingResult:
        self.calls += 1
        await self._heartbeat_seen.wait()
        return self.outcome


class _HeartbeatRepository(_Repository):
    def __init__(self, lease: OfficialSyncLease) -> None:
        super().__init__(lease)
        self.heartbeat_seen = asyncio.Event()

    async def heartbeat(self, **_: object) -> OfficialSyncLease:
        self.heartbeat_calls += 1
        self.lease = OfficialSyncLease(
            sync_job_id=self.lease.sync_job_id,
            source_id=self.lease.source_id,
            source_config_version=self.lease.source_config_version,
            lease_owner=self.lease.lease_owner,
            lease_token=self.lease.lease_token,
            lease_expires_at=self.lease.lease_expires_at,
            attempt_number=self.lease.attempt_number,
            version=self.lease.version + 1,
        )
        self.heartbeat_seen.set()
        return self.lease


@pytest.mark.asyncio
async def test_heartbeat_refreshes_the_cas_version_used_for_completion() -> None:
    repository = _HeartbeatRepository(_lease())
    ingestion = _SlowIngestion(repository.heartbeat_seen)

    await _runner(
        repository,
        _Provider(_fetch()),
        ingestion,
        config=_config(heartbeat=timedelta(milliseconds=1)),
    ).run(sync_job_id=repository.lease.sync_job_id)

    assert repository.heartbeat_calls == 1
    assert repository.processed_versions == [repository.lease.version]


def test_unconfigured_celery_task_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    import apps.worker.worker.policy.tasks as task_module

    monkeypatch.setattr(task_module, "_runner", task_module._FailClosedRunner())
    with pytest.raises(OfficialSyncNotConfigured):
        sync_source.run(str(uuid4()))


def test_celery_task_passes_only_the_sync_job_id(monkeypatch: pytest.MonkeyPatch) -> None:
    import apps.worker.worker.policy.tasks as task_module

    received: list[UUID] = []

    class _TaskRunner:
        async def run(self, *, sync_job_id: UUID) -> None:
            received.append(sync_job_id)

    task_id = uuid4()
    monkeypatch.setattr(task_module, "_runner", _TaskRunner())
    configure_official_sync_runner(_TaskRunner())
    sync_source.run(str(task_id))
    assert received == [task_id]
