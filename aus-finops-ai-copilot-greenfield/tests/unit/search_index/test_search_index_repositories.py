from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import CaseAttachment
from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.search_index import (
    SearchIndexJob,
    SearchIndexVerification,
    SourceIndexManifest,
)
from apps.api.app.repositories.search_index_job_repository import SearchIndexJobRepository
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.search_index_types import (
    ClaimedSearchIndexJob,
    JobClaimRejected,
    SearchCollectionFamily,
    SearchIndexOperation,
)


def test_search_index_repository_exposes_lease_and_strong_verification_boundaries() -> None:
    assert SearchIndexJob.__tablename__ == "search_index_jobs"
    assert callable(SearchIndexJobRepository.claim)
    assert callable(SearchIndexJobRepository.complete_after_verification)
    assert callable(SearchIndexJobRepository.list_expired_for_watchdog)


@pytest.mark.asyncio
async def test_search_job_can_only_be_claimed_once_then_completed_with_manifest_proof() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    tenant_id, source_id, source_version_id = uuid4(), uuid4(), uuid4()
    job = SearchIndexJob(
        tenant_id=tenant_id,
        operation=SearchIndexOperation.RECONCILE_SOURCE.value,
        collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        physical_collection="test-v1",
        source_id=source_id,
        source_version_id=source_version_id,
        expected_content_hash="a" * 64,
        embedding_config_version="embedding-test",
        retrieval_config_version="retrieval-test",
        idempotency_key="b" * 64,
        available_at=now,
    )
    try:
        async with factory() as session:
            session.add(job)
            source = EvidenceSource(
                tenant_id=tenant_id,
                case_id=uuid4(),
                source_id=source_id,
                source_kind="attachment",
                source_role="attachment",
                created_by_type="system",
            )
            attachment = CaseAttachment(
                tenant_id=tenant_id,
                case_id=uuid4(),
                source_id=source_id,
                pending_source_version_id=source_version_id,
                processing_status="indexing",
                extraction_quality="low_confidence_ocr",
                client_request_id=uuid4().hex,
            )
            source_version = EvidenceSourceVersion(
                tenant_id=tenant_id,
                source_id=source_id,
                source_version_id=source_version_id,
                version_number=1,
                processing_status="indexing",
            )
            session.add_all((source, attachment, source_version))
            await session.commit()
            repository = SearchIndexJobRepository(session)
            claimed = await repository.claim(
                job_id=job.job_id,
                worker_id="worker-a",
                lease_token=uuid4(),
                now=now,
                lease_until=now + timedelta(minutes=1),
            )
            assert isinstance(claimed, ClaimedSearchIndexJob)
            rejected = await repository.claim(
                job_id=job.job_id,
                worker_id="worker-b",
                lease_token=uuid4(),
                now=now,
                lease_until=now + timedelta(minutes=1),
            )
            assert isinstance(rejected, JobClaimRejected)
            assert rejected.reason == "lease_held"
            manifest = SourceIndexManifest(
                tenant_id=tenant_id,
                source_id=source_id,
                source_version_id=source_version_id,
                expected_child_count=0,
                aggregate_identity_hash="c" * 64,
                aggregate_content_hash="d" * 64,
                collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
                physical_collection="test-v1",
                embedding_config_version="embedding-test",
                retrieval_config_version="retrieval-test",
                reconciliation_status="complete",
                proof_at=now,
            )
            session.add(manifest)
            await session.flush()
            completed = await repository.complete_after_verification(
                job_id=job.job_id,
                lease_owner=claimed.lease_owner,
                lease_token=claimed.lease_token,
                expected_version=claimed.version,
                verification_ref=manifest.manifest_id,
                now=now,
            )
            assert completed is not None
            assert completed.status == "completed"
            assert attachment.processing_status == "ready_with_warning"
            assert attachment.warning_codes == ["low_confidence_ocr"]
            assert source_version.processing_status == "ready_with_warning"
            assert attachment.current_source_version_id == source_version_id
            assert attachment.pending_source_version_id is None
            assert source.current_source_version_id == source_version_id
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_chunk_job_requires_a_matching_strong_readback_record_to_complete() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    tenant_id, source_id, source_version_id, chunk_id = uuid4(), uuid4(), uuid4(), uuid4()
    job = SearchIndexJob(
        tenant_id=tenant_id,
        operation=SearchIndexOperation.UPSERT_CHUNK.value,
        collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        physical_collection="test-v1",
        source_id=source_id,
        source_version_id=source_version_id,
        chunk_id=chunk_id,
        expected_content_hash="a" * 64,
        embedding_config_version="embedding-test",
        retrieval_config_version="retrieval-test",
        idempotency_key="c" * 64,
        available_at=now,
    )
    reconcile = SearchIndexJob(
        tenant_id=tenant_id,
        operation=SearchIndexOperation.RECONCILE_SOURCE.value,
        collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        physical_collection="test-v1",
        source_id=source_id,
        source_version_id=source_version_id,
        expected_content_hash="b" * 64,
        embedding_config_version="embedding-test",
        retrieval_config_version="retrieval-test",
        idempotency_key="d" * 64,
        available_at=now,
    )
    manifest = SourceIndexManifest(
        tenant_id=tenant_id,
        source_id=source_id,
        source_version_id=source_version_id,
        expected_child_count=1,
        aggregate_identity_hash="e" * 64,
        aggregate_content_hash="f" * 64,
        collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        physical_collection="test-v1",
        embedding_config_version="embedding-test",
        retrieval_config_version="retrieval-test",
    )
    try:
        async with factory() as session:
            session.add_all((job, reconcile, manifest))
            await session.commit()
            repository = SearchIndexJobRepository(session)
            claimed = await repository.claim(
                job_id=job.job_id,
                worker_id="worker-a",
                lease_token=uuid4(),
                now=now,
                lease_until=now + timedelta(minutes=1),
            )
            assert isinstance(claimed, ClaimedSearchIndexJob)
            verification = SearchIndexVerification(
                job_id=job.job_id,
                tenant_id=tenant_id,
                physical_collection="test-v1",
                entity_id="b" * 64,
                expected_content_hash="a" * 64,
                observed_identity_hash="c" * 64,
                observed_projection_hash="d" * 64,
                consistency_level="strong",
                status="verified",
                observed_metadata={"page_start": 1},
            )
            session.add(verification)
            await session.flush()
            completed = await repository.complete_chunk_after_strong_readback(
                job_id=job.job_id,
                lease_owner=claimed.lease_owner,
                lease_token=claimed.lease_token,
                expected_version=claimed.version,
                verification_id=verification.verification_id,
                now=now,
            )
            assert completed is not None
            assert completed.status == "completed"
            outbox = await session.scalar(select(OutboxEvent))
            assert outbox is not None
            assert outbox.reference_id == reconcile.job_id
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_platform_job_uses_null_safe_tenant_matching_for_verification_and_reconciliation() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    source_id, source_version_id, chunk_id = uuid4(), uuid4(), uuid4()
    job_common = {
        "scope_kind": KnowledgeScopeKind.PLATFORM.value,
        "tenant_id": None,
        "collection_family": SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS.value,
        "physical_collection": "official-policy-v1",
        "source_id": source_id,
        "source_version_id": source_version_id,
        "embedding_config_version": "embedding-test",
        "retrieval_config_version": "retrieval-test",
        "available_at": now,
    }
    chunk_job = SearchIndexJob(
        **job_common,
        operation=SearchIndexOperation.UPSERT_CHUNK.value,
        chunk_id=chunk_id,
        expected_content_hash="a" * 64,
        idempotency_key="b" * 64,
    )
    reconcile_job = SearchIndexJob(
        **job_common,
        operation=SearchIndexOperation.RECONCILE_SOURCE.value,
        expected_content_hash="c" * 64,
        idempotency_key="d" * 64,
    )
    manifest = SourceIndexManifest(
        scope_kind=KnowledgeScopeKind.PLATFORM.value,
        tenant_id=None,
        source_id=source_id,
        source_version_id=source_version_id,
        expected_child_count=1,
        aggregate_identity_hash="e" * 64,
        aggregate_content_hash="f" * 64,
        collection_family=SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS.value,
        physical_collection="official-policy-v1",
        embedding_config_version="embedding-test",
        retrieval_config_version="retrieval-test",
        searchable_verified_count=1,
        reconciliation_status="complete",
        proof_at=now,
    )
    try:
        async with factory() as session:
            session.add_all((chunk_job, reconcile_job, manifest))
            await session.commit()
            repository = SearchIndexJobRepository(session)
            claimed_chunk = await repository.claim(
                job_id=chunk_job.job_id,
                worker_id="worker-a",
                lease_token=uuid4(),
                now=now,
                lease_until=now + timedelta(minutes=1),
            )
            assert isinstance(claimed_chunk, ClaimedSearchIndexJob)
            verification = SearchIndexVerification(
                job_id=chunk_job.job_id,
                scope_kind=KnowledgeScopeKind.PLATFORM.value,
                tenant_id=None,
                physical_collection="official-policy-v1",
                entity_id="a" * 64,
                expected_content_hash="a" * 64,
                observed_identity_hash="b" * 64,
                observed_projection_hash="c" * 64,
                consistency_level="strong",
                status="verified",
                observed_metadata={},
            )
            session.add(verification)
            await session.flush()
            completed_chunk = await repository.complete_chunk_after_strong_readback(
                job_id=chunk_job.job_id,
                lease_owner=claimed_chunk.lease_owner,
                lease_token=claimed_chunk.lease_token,
                expected_version=claimed_chunk.version,
                verification_id=verification.verification_id,
                now=now,
            )
            assert completed_chunk is not None
            outbox = await session.scalar(select(OutboxEvent))
            assert outbox is not None
            assert outbox.scope_kind == KnowledgeScopeKind.PLATFORM.value
            assert outbox.tenant_id is None

            claimed_reconcile = await repository.claim(
                job_id=reconcile_job.job_id,
                worker_id="worker-a",
                lease_token=uuid4(),
                now=now,
                lease_until=now + timedelta(minutes=1),
            )
            assert isinstance(claimed_reconcile, ClaimedSearchIndexJob)
            completed_reconcile = await repository.complete_after_verification(
                job_id=reconcile_job.job_id,
                lease_owner=claimed_reconcile.lease_owner,
                lease_token=claimed_reconcile.lease_token,
                expected_version=claimed_reconcile.version,
                verification_ref=manifest.manifest_id,
                now=now,
            )
            assert completed_reconcile is not None
    finally:
        await engine.dispose()
