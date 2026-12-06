from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app import models  # noqa: F401
from apps.api.app.db.base import Base
from apps.api.app.models.official_source import (
    OfficialSourceAllowlist,
    OfficialSourceAllowlistVersion,
    OfficialSourceConditionalValidator,
    OfficialSourceSyncAttempt,
    OfficialSourceSyncJob,
    OfficialSyncReceipt,
)
from apps.worker.worker.policy.sync_runner import (
    OfficialSyncLease,
    OfficialSyncProcessingOutcome,
    OfficialSyncProcessingResult,
)
from apps.worker.worker.services.postgres_official_sync_port import PostgresOfficialSyncPort
from packages.policy_sources.contracts import OfficialFetchResult
from packages.policy_sources.etag_protection import FernetConditionalEtagProtector

NOW = datetime(2026, 8, 17, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class _Seed:
    source_id: UUID
    config_version: str
    sync_job_id: UUID


@pytest.fixture
async def sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _seed(sessions: async_sessionmaker[AsyncSession], *, with_validator: bool = False) -> _Seed:
    source_id = uuid4()
    config_id = uuid4()
    source = OfficialSourceAllowlist(
        source_id=source_id,
        authority="ASIC",
        jurisdiction="AU",
        lifecycle_status="active",
        current_allowlist_version_id=config_id,
        version=1,
    )
    version = OfficialSourceAllowlistVersion(
        allowlist_version_id=config_id,
        source_id=source_id,
        https_origin="https://www.asic.gov.au",
        allowed_path_prefixes=["/policy"],
        entrypoint_url="https://www.asic.gov.au/policy/current.pdf",
        redirect_policy="same_origin",
        expected_content_types=["application/pdf"],
        sync_schedule_ref="daily",
        proposal_request_id=uuid4(),
        configuration_hash="a" * 64,
        version_number=1,
    )
    job = OfficialSourceSyncJob(
        source_id=source_id,
        source_config_version=str(config_id),
        status="pending",
        cancel_requested=False,
        attempts=0,
        available_at=NOW,
        version=1,
    )
    async with sessions() as session, session.begin():
        session.add_all((source, version, job))
        if with_validator:
            protector = _protector()
            protected = protector.seal(etag='"etag-v1"')
            session.add(
                OfficialSourceConditionalValidator(
                    source_id=source_id,
                    source_config_version=str(config_id),
                    etag_ciphertext=protected.ciphertext,
                    etag_key_ref=protected.key_ref,
                    etag_fingerprint=protected.fingerprint,
                    last_modified=NOW,
                    version=1,
                )
            )
    return _Seed(source_id=source_id, config_version=str(config_id), sync_job_id=job.sync_job_id)


def _protector() -> FernetConditionalEtagProtector:
    return FernetConditionalEtagProtector(key=Fernet.generate_key().decode("ascii"), key_ref="worker-key-v1")


def _fetch(*, not_modified: bool, protected_etag: object = None) -> OfficialFetchResult:
    return OfficialFetchResult(
        final_url="https://www.asic.gov.au/policy/current.pdf",
        status_code=304 if not_modified else 200,
        content_type="application/pdf",
        body_stream_ref=None if not_modified else uuid4(),
        not_modified=not_modified,
        content_length=None if not_modified else 10,
        protected_etag=protected_etag,
        etag_fingerprint=getattr(protected_etag, "fingerprint", None),
        last_modified=NOW,
    )


async def _claim(port: PostgresOfficialSyncPort, seed: _Seed) -> OfficialSyncLease:
    claimed = await port.claim(
        sync_job_id=seed.sync_job_id,
        worker_id="official-sync-worker",
        lease_token=uuid4(),
        now=NOW,
        lease_until=NOW + timedelta(minutes=1),
    )
    assert isinstance(claimed, OfficialSyncLease)
    return claimed


@pytest.mark.asyncio
async def test_port_maps_claim_loads_current_source_and_opens_worker_only_etag(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    seed = await _seed(sessions, with_validator=True)
    protector = _protector()
    async with sessions() as session, session.begin():
        validator = await session.scalar(select(OfficialSourceConditionalValidator))
        assert validator is not None
        protected = protector.seal(etag='"etag-v1"')
        validator.etag_ciphertext = protected.ciphertext
        validator.etag_key_ref = protected.key_ref
        validator.etag_fingerprint = protected.fingerprint
    port = PostgresOfficialSyncPort(sessions, etag_protector=protector)

    lease = await _claim(port, seed)
    source = await port.load_approved_source(
        source_id=seed.source_id,
        source_config_version=seed.config_version,
    )
    headers = await port.conditional_headers(
        source_id=seed.source_id,
        source_config_version=seed.config_version,
    )
    refreshed = await port.heartbeat(
        lease=lease,
        now=NOW,
        lease_until=NOW + timedelta(minutes=2),
    )

    assert lease.version == 2
    assert source is not None
    assert source.entrypoint_url == "https://www.asic.gov.au/policy/current.pdf"
    assert headers.if_none_match == '"etag-v1"'
    assert headers.if_modified_since is not None
    assert headers.if_modified_since.replace(tzinfo=UTC) == NOW
    assert refreshed is not None
    assert refreshed.version == 3


@pytest.mark.asyncio
async def test_port_rejects_a_protected_etag_when_the_worker_key_is_not_configured(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    seed = await _seed(sessions, with_validator=True)
    port = PostgresOfficialSyncPort(sessions)

    with pytest.raises(RuntimeError, match="ETag protector"):
        await port.conditional_headers(
            source_id=seed.source_id,
            source_config_version=seed.config_version,
        )


@pytest.mark.asyncio
async def test_port_completes_receipts_without_persisting_fetch_url_or_body_reference(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    not_modified = await _seed(sessions)
    port = PostgresOfficialSyncPort(sessions)
    not_modified_lease = await _claim(port, not_modified)

    assert await port.complete_not_modified(
        lease=not_modified_lease,
        fetched=_fetch(not_modified=True),
        now=NOW,
    )
    async with sessions() as session:
        receipt = await session.scalar(select(OfficialSyncReceipt))
        assert receipt is not None
        assert receipt.content_hash is None
        assert receipt.final_canonical_url is None
        assert "final_url" not in receipt.response_metadata
        assert "body_stream_ref" not in receipt.response_metadata

    processed = await _seed(sessions)
    processed_lease = await _claim(port, processed)
    result = OfficialSyncProcessingResult(
        outcome=OfficialSyncProcessingOutcome.COMPLETED,
        content_hash="b" * 64,
    )

    assert await port.complete_processed(
        lease=processed_lease,
        fetched=_fetch(not_modified=False),
        processed=result,
        now=NOW,
    )
    async with sessions() as session:
        receipts = (await session.scalars(select(OfficialSyncReceipt))).all()
        assert [receipt.content_hash for receipt in receipts] == [None, "b" * 64]


@pytest.mark.asyncio
async def test_port_uses_lease_cas_for_cancellation_retry_and_failure(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    cancelled = await _seed(sessions)
    port = PostgresOfficialSyncPort(sessions)
    cancelled_lease = await _claim(port, cancelled)
    async with sessions() as session, session.begin():
        await session.execute(
            update(OfficialSourceSyncJob)
            .where(OfficialSourceSyncJob.sync_job_id == cancelled.sync_job_id)
            .values(cancel_requested=True)
        )

    assert await port.is_cancel_requested(lease=cancelled_lease)
    assert await port.cancelled(lease=cancelled_lease, now=NOW)

    retried = await _seed(sessions)
    first_lease = await _claim(port, retried)
    assert await port.retry_pending(lease=first_lease, error_code="upstream_timeout", now=NOW)
    second_lease = await _claim(port, retried)
    assert await port.fail(lease=second_lease, error_code="invalid_content", now=NOW)

    async with sessions() as session:
        attempts = (await session.scalars(select(OfficialSourceSyncAttempt))).all()
        assert [attempt.outcome for attempt in attempts] == [
            "claimed",
            "cancelled",
            "claimed",
            "retry_pending",
            "claimed",
            "failed",
        ]
