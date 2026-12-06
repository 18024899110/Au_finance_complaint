from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotLifecycleState,
    OfficialSourceAllowlist,
    OfficialSourceSyncAttempt,
    OfficialSourceSyncJob,
    OfficialSyncReceipt,
)
from apps.api.app.repositories.official_source_repository import OfficialSourceRepository
from packages.policy_sources.contracts import ProtectedConditionalEtag
from packages.schemas.ownership_types import KnowledgeScopeKind


async def _active_source(session: AsyncSession) -> tuple[OfficialSourceAllowlist, str]:
    config_id = uuid4()
    source = OfficialSourceAllowlist(
        authority="ASIC",
        jurisdiction="AU",
        lifecycle_status="active",
        current_allowlist_version_id=config_id,
        version=1,
    )
    session.add(source)
    await session.flush()
    return source, str(config_id)


async def _sync_job(
    session: AsyncSession,
    *,
    source: OfficialSourceAllowlist,
    config_version: str,
    now: datetime,
) -> OfficialSourceSyncJob:
    job = OfficialSourceSyncJob(
        source_id=source.source_id,
        source_config_version=config_version,
        status="pending",
        cancel_requested=False,
        attempts=0,
        available_at=now,
        version=1,
    )
    session.add(job)
    await session.flush()
    return job


@pytest.mark.asyncio
async def test_sync_job_claim_is_atomic_and_returns_typed_rejection(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    source, config_version = await _active_source(session)
    job = await _sync_job(session, source=source, config_version=config_version, now=now)

    repository = OfficialSourceRepository(session)
    claim = await repository.claim_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-a",
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    second = await repository.claim_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-b",
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=1),
    )

    assert claim.lease_owner == "worker-a"
    assert second.reason == "already_claimed"
    attempts = (await session.scalars(select(OfficialSourceSyncAttempt))).all()
    assert [(attempt.attempt_number, attempt.outcome) for attempt in attempts] == [(1, "claimed")]


@pytest.mark.asyncio
async def test_claim_rejects_a_suspended_or_stale_source_configuration(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    source, config_version = await _active_source(session)
    job = await _sync_job(session, source=source, config_version=config_version, now=now)
    source.lifecycle_status = "suspended"
    await session.flush()

    rejected = await OfficialSourceRepository(session).claim_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-a",
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=1),
    )

    assert rejected.reason == "stale_version"
    assert (await session.scalars(select(OfficialSourceSyncAttempt))).all() == []


@pytest.mark.asyncio
async def test_cas_transitions_append_attempts_and_record_a_304_without_content_hash(
    session: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    source, config_version = await _active_source(session)
    job = await _sync_job(session, source=source, config_version=config_version, now=now)
    repository = OfficialSourceRepository(session)
    token = uuid4()
    claim = await repository.claim_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-a",
        lease_token=token,
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    assert not isinstance(claim, type(None))
    await session.refresh(job)

    heartbeat = await repository.heartbeat_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-a",
        lease_token=token,
        expected_version=job.version,
        now=now,
        lease_until=now + timedelta(minutes=2),
    )
    assert heartbeat is not None
    await session.refresh(job)
    receipt = await repository.complete_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-a",
        lease_token=token,
        expected_version=job.version,
        now=now,
        result_kind="not_modified",
        response_metadata={"status_code": 304, "etag_fingerprint": "etag-hmac-v1"},
        content_hash=None,
    )

    assert receipt is not None
    assert receipt.sync_job_id == job.sync_job_id
    assert receipt.attempt_number == 1
    assert receipt.content_hash is None
    await session.refresh(job)
    assert job.status == "completed"
    attempts = (await session.scalars(select(OfficialSourceSyncAttempt))).all()
    assert [attempt.outcome for attempt in attempts] == ["claimed", "completed"]
    assert (await session.scalars(select(OfficialSyncReceipt))).one().final_canonical_url is None


@pytest.mark.asyncio
async def test_expired_lease_recovery_appends_attempt_and_enqueues_platform_outbox(
    session: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    source, config_version = await _active_source(session)
    job = await _sync_job(session, source=source, config_version=config_version, now=now)
    job.status = "processing"
    job.attempts = 1
    job.lease_owner = "crashed-worker"
    job.lease_token = uuid4()
    job.lease_expires_at = now - timedelta(seconds=1)
    job.version = 4
    await session.flush()

    recovered = await OfficialSourceRepository(session).recover_expired_sync_jobs(now=now)

    assert recovered == (job.sync_job_id,)
    await session.refresh(job)
    assert job.status == "retry_pending"
    assert job.lease_owner is None
    attempts = (await session.scalars(select(OfficialSourceSyncAttempt))).all()
    assert [(attempt.attempt_number, attempt.outcome) for attempt in attempts] == [(1, "lease_expired")]
    event = (await session.scalars(select(OutboxEvent))).one()
    assert event.scope_kind == KnowledgeScopeKind.PLATFORM.value
    assert event.tenant_id is None
    assert event.reference_id == job.sync_job_id


@pytest.mark.asyncio
async def test_retry_and_failure_cas_transitions_append_attempts(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    source, config_version = await _active_source(session)
    job = await _sync_job(session, source=source, config_version=config_version, now=now)
    repository = OfficialSourceRepository(session)
    first_token = uuid4()
    await repository.claim_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-a",
        lease_token=first_token,
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    await session.refresh(job)

    retried = await repository.retry_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-a",
        lease_token=first_token,
        expected_version=job.version,
        error_code="upstream_timeout",
        available_at=now,
        now=now,
    )

    assert retried is not None
    await session.refresh(job)
    assert job.status == "retry_pending"
    second_token = uuid4()
    await repository.claim_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-b",
        lease_token=second_token,
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    await session.refresh(job)
    failed = await repository.fail_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-b",
        lease_token=second_token,
        expected_version=job.version,
        error_code="unsupported_content_type",
        now=now,
    )

    assert failed is not None
    await session.refresh(job)
    assert job.status == "failed"
    attempts = (await session.scalars(select(OfficialSourceSyncAttempt))).all()
    assert [(attempt.attempt_number, attempt.outcome) for attempt in attempts] == [
        (1, "claimed"),
        (1, "retry_pending"),
        (2, "claimed"),
        (2, "failed"),
    ]


@pytest.mark.asyncio
async def test_completion_receipt_rejects_url_body_and_object_key_metadata(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    source, config_version = await _active_source(session)
    job = await _sync_job(session, source=source, config_version=config_version, now=now)
    repository = OfficialSourceRepository(session)
    token = uuid4()
    await repository.claim_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-a",
        lease_token=token,
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    await session.refresh(job)

    with pytest.raises(ValueError, match="prohibited"):
        await repository.complete_sync_job(
            sync_job_id=job.sync_job_id,
            worker_id="worker-a",
            lease_token=token,
            expected_version=job.version,
            now=now,
            result_kind="not_modified",
            response_metadata={"status_code": 304, "final_url": "https://unsafe.example"},
            content_hash=None,
        )


@pytest.mark.asyncio
async def test_completion_persists_only_an_opaque_conditional_etag(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    source, config_version = await _active_source(session)
    job = await _sync_job(session, source=source, config_version=config_version, now=now)
    repository = OfficialSourceRepository(session)
    token = uuid4()
    await repository.claim_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-a",
        lease_token=token,
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    await session.refresh(job)

    protected = ProtectedConditionalEtag(
        ciphertext="opaque-ciphertext", key_ref="worker-only-key-v1", fingerprint="f" * 64
    )
    receipt = await repository.complete_sync_job(
        sync_job_id=job.sync_job_id,
        worker_id="worker-a",
        lease_token=token,
        expected_version=job.version,
        now=now,
        result_kind="fetched",
        response_metadata={"status_code": 200, "etag_fingerprint": protected.fingerprint},
        content_hash="a" * 64,
        protected_etag=protected,
        last_modified=now,
    )

    assert receipt is not None
    validator = await repository.load_conditional_validator(
        source_id=source.source_id, source_config_version=config_version
    )
    assert validator is not None
    assert validator.etag_ciphertext == "opaque-ciphertext"
    assert validator.etag_key_ref == "worker-only-key-v1"
    assert validator.etag_fingerprint == protected.fingerprint
    assert "opaque-ciphertext" not in str(receipt.response_metadata)


@pytest.mark.asyncio
async def test_applicable_snapshot_lookup_requires_exact_authority_scope_ids(
    session: AsyncSession,
) -> None:
    permitted = OfficialSourceAllowlist(
        authority="ASIC", jurisdiction="AU", lifecycle_status="active", version=1
    )
    excluded = OfficialSourceAllowlist(
        authority="APRA", jurisdiction="AU", lifecycle_status="active", version=1
    )
    session.add_all((permitted, excluded))
    await session.flush()
    permitted_snapshot = OfficialSnapshot(
                source_id=permitted.source_id,
                source_version_id=uuid4(),
                authority=permitted.authority,
                jurisdiction="AU",
                snapshot_version=1,
                effective_from=date(2026, 1, 1),
                sanitized_object_ref="official/permitted",
                approval_status="approved",
                activation_status="active",
                content_hash="a" * 64,
            )
    excluded_snapshot = OfficialSnapshot(
                source_id=excluded.source_id,
                source_version_id=uuid4(),
                authority=excluded.authority,
                jurisdiction="AU",
                snapshot_version=1,
                effective_from=date(2026, 1, 1),
                sanitized_object_ref="official/excluded",
                approval_status="approved",
                activation_status="active",
                content_hash="b" * 64,
            )
    session.add_all((permitted_snapshot, excluded_snapshot))
    await session.flush()
    session.add_all(
        (
            OfficialSnapshotLifecycleState(
                snapshot_id=permitted_snapshot.snapshot_id,
                source_id=permitted.source_id,
                source_version_id=permitted_snapshot.source_version_id,
                approval_status="approved",
                activation_status="active",
                version=1,
            ),
            OfficialSnapshotLifecycleState(
                snapshot_id=excluded_snapshot.snapshot_id,
                source_id=excluded.source_id,
                source_version_id=excluded_snapshot.source_version_id,
                approval_status="approved",
                activation_status="active",
                version=1,
            ),
        )
    )
    await session.flush()

    repository = OfficialSourceRepository(session)
    matching = await repository.list_approved_applicable_snapshots(
        source_ids=frozenset({permitted.source_id}),
        jurisdiction="AU",
        applicability_date=date(2026, 8, 17),
    )

    assert tuple(snapshot.source_id for snapshot in matching) == (permitted.source_id,)
    assert (
        await repository.list_approved_applicable_snapshots(
            source_ids=frozenset(),
            jurisdiction="AU",
            applicability_date=date(2026, 8, 17),
        )
    ) == ()
