from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import CaseAttachment, SourceChunk
from apps.api.app.models.evidence import EvidenceSourceVersion
from apps.api.app.models.search_index import SearchIndexJob, SourceIndexManifest
from apps.milvus_worker.postgres_ports import IndexProjectionUnavailable, PostgresSourceReconciler
from apps.milvus_worker.projection_builder import MilvusChunkProjection
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.search_index_types import (
    ClaimedSearchIndexJob,
    SearchCollectionFamily,
    SearchIndexJobStatus,
    SearchIndexOperation,
)


class _Milvus:
    def __init__(self, projection: MilvusChunkProjection, *, mismatch: bool = False) -> None:
        self._projection = projection
        self._mismatch = mismatch

    async def query_by_entity_id(
        self, *, physical_collection: str, entity_id: str
    ) -> dict[str, object]:
        record = self._projection.to_milvus_record()
        record["entity_id"] = entity_id
        if self._mismatch:
            record["content_hash"] = "wrong"
        return record


async def _seed(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[ClaimedSearchIndexJob, SourceIndexManifest, MilvusChunkProjection]:
    tenant_id, case_id, source_id, source_version_id = (uuid4() for _ in range(4))
    chunk = SourceChunk(
        scope_kind=KnowledgeScopeKind.TENANT.value,
        tenant_id=tenant_id,
        case_id=case_id,
        source_id=source_id,
        source_version_id=source_version_id,
        chunk_kind="child",
        parent_chunk_id=uuid4(),
        ordinal=1,
        canonical_text="canonical child",
        search_text="searchable child",
        canonical_text_hash="a" * 64,
        search_text_hash="b" * 64,
        token_count=2,
        first_page_number=1,
        last_page_number=1,
        extraction_quality="normal",
        chunk_config_version="chunk-eval-v1",
        search_projection_config_version="projection-eval-v1",
    )
    async with factory() as session, session.begin():
        source_version = EvidenceSourceVersion(
            scope_kind=KnowledgeScopeKind.TENANT.value,
            tenant_id=tenant_id,
            source_id=source_id,
            version_number=1,
            sanitized_checksum="c" * 64,
            processing_status="indexing",
        )
        attachment = CaseAttachment(
            tenant_id=tenant_id,
            case_id=case_id,
            source_id=source_id,
            pending_source_version_id=source_version_id,
            processing_status="indexing",
            lifecycle_status="active",
            client_request_id=uuid4().hex,
        )
        source_version.source_version_id = source_version_id
        session.add_all((chunk, attachment, source_version))
        await session.flush()
        child_job = SearchIndexJob(
            scope_kind=KnowledgeScopeKind.TENANT.value,
            tenant_id=tenant_id,
            operation=SearchIndexOperation.UPSERT_CHUNK.value,
            collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
            physical_collection="case_attachment_chunks_test_v1",
            source_id=source_id,
            source_version_id=source_version_id,
            chunk_id=chunk.chunk_id,
            expected_content_hash=chunk.search_text_hash,
            embedding_config_version="embedding-eval-v1",
            retrieval_config_version="projection-eval-v1",
            status=SearchIndexJobStatus.COMPLETED.value,
            idempotency_key="c" * 64,
        )
        session.add(child_job)
        manifest = SourceIndexManifest(
            scope_kind=KnowledgeScopeKind.TENANT.value,
            tenant_id=tenant_id,
            source_id=source_id,
            source_version_id=source_version_id,
            expected_child_count=1,
            aggregate_identity_hash="d" * 64,
            aggregate_content_hash="e" * 64,
            collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
            physical_collection="case_attachment_chunks_test_v1",
            embedding_config_version="embedding-eval-v1",
            retrieval_config_version="projection-eval-v1",
        )
        session.add(manifest)
        reconcile_job = ClaimedSearchIndexJob(
            job_id=uuid4(),
            scope_kind=KnowledgeScopeKind.TENANT,
            tenant_id=tenant_id,
            operation=SearchIndexOperation.RECONCILE_SOURCE,
            collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS,
            physical_collection="case_attachment_chunks_test_v1",
            source_id=source_id,
            source_version_id=source_version_id,
            chunk_id=None,
            expected_content_hash=manifest.aggregate_content_hash,
            embedding_config_version="embedding-eval-v1",
            retrieval_config_version="projection-eval-v1",
            lease_owner="worker-test",
            lease_token=uuid4(),
            lease_expires_at=datetime(2026, 8, 17, tzinfo=UTC),
            version=2,
        )
        projection = MilvusChunkProjection(
            entity_id="f" * 64,
            tenant_id=str(tenant_id),
            case_id=str(case_id),
            attachment_id=str(attachment.attachment_id),
            source_version_id=str(source_version_id),
            child_chunk_id=str(chunk.chunk_id),
            parent_chunk_id=str(chunk.parent_chunk_id),
            content_hash=chunk.search_text_hash,
            canonical_version="1",
            chunk_config_version=chunk.chunk_config_version,
            projection_config_version=chunk.search_projection_config_version,
            embedding_config_version="embedding-eval-v1",
            retrieval_config_version="projection-eval-v1",
            index_visibility="staged",
            page_start=chunk.first_page_number,
            page_end=chunk.last_page_number,
            search_text=chunk.search_text,
        )
        return reconcile_job, manifest, projection


@pytest.mark.asyncio
async def test_reconciler_writes_manifest_proof_only_after_every_strong_readback() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        job, manifest, projection = await _seed(factory)
        manifest_id = await PostgresSourceReconciler(
            session_factory=factory,
            milvus=_Milvus(projection),
            clock=lambda: datetime(2026, 8, 17, tzinfo=UTC),
        ).reconcile(job=job)
        async with factory() as session:
            updated = await session.get(SourceIndexManifest, manifest_id)
            assert updated is not None
            assert updated.reconciliation_status == "complete"
            assert updated.searchable_verified_count == manifest.expected_child_count
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_reconciler_rejects_a_mismatched_child_without_writing_proof() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        job, manifest, projection = await _seed(factory)
        reconciler = PostgresSourceReconciler(
            session_factory=factory,
            milvus=_Milvus(projection, mismatch=True),
            clock=lambda: datetime(2026, 8, 17, tzinfo=UTC),
        )
        with pytest.raises(IndexProjectionUnavailable, match="strong_readback_failed"):
            await reconciler.reconcile(job=job)
        async with factory() as session:
            unchanged = await session.scalar(
                select(SourceIndexManifest).where(SourceIndexManifest.manifest_id == manifest.manifest_id)
            )
            assert unchanged is not None
            assert unchanged.reconciliation_status == "pending"
            assert unchanged.proof_at is None
    finally:
        await engine.dispose()
