from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import CaseAttachment, SourceChunk
from apps.api.app.models.conversation import Case
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotLifecycleState,
    OfficialSourceAllowlist,
)
from apps.api.app.models.security import Tenant
from apps.milvus_worker.policy_projection_builder import OfficialPolicyProjection
from apps.milvus_worker.postgres_ports import (
    IndexProjectionUnavailable,
    PostgresChunkProjectionLoader,
)
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.search_index_types import (
    ClaimedSearchIndexJob,
    SearchCollectionFamily,
    SearchIndexOperation,
)


async def _seed(factory: async_sessionmaker[AsyncSession]) -> ClaimedSearchIndexJob:
    async with factory() as session, session.begin():
        tenant = Tenant()
        session.add(tenant)
        await session.flush()
        case = Case(tenant_id=tenant.tenant_id)
        source = EvidenceSource(
            scope_kind=KnowledgeScopeKind.TENANT.value,
            tenant_id=tenant.tenant_id,
            case_id=case.case_id,
            source_kind="attachment",
            source_role="attachment",
            created_by_type="system",
        )
        session.add_all((case, source))
        await session.flush()
        version = EvidenceSourceVersion(
            source_id=source.source_id,
            scope_kind=KnowledgeScopeKind.TENANT.value,
            tenant_id=tenant.tenant_id,
            version_number=1,
            sanitized_checksum="a" * 64,
            processing_status="indexing",
        )
        session.add(version)
        await session.flush()
        attachment = CaseAttachment(
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_id=source.source_id,
                pending_source_version_id=version.source_version_id,
                processing_status="indexing",
                lifecycle_status="active",
                client_request_id=uuid4().hex,
            )
        session.add(attachment)
        child = SourceChunk(
            scope_kind=KnowledgeScopeKind.TENANT.value,
            tenant_id=tenant.tenant_id,
            case_id=case.case_id,
            source_id=source.source_id,
            source_version_id=version.source_version_id,
            chunk_kind="child",
            parent_chunk_id=uuid4(),
            ordinal=1,
            canonical_text="authoritative child",
            search_text="authoritative child",
            canonical_text_hash="b" * 64,
            search_text_hash="c" * 64,
            token_count=2,
            first_page_number=1,
            last_page_number=1,
            extraction_quality="normal",
            chunk_config_version="chunk-eval-v1",
            search_projection_config_version="projection-eval-v1",
        )
        session.add(child)
        await session.flush()
        return ClaimedSearchIndexJob(
            job_id=uuid4(),
            scope_kind=KnowledgeScopeKind.TENANT,
            tenant_id=tenant.tenant_id,
            operation=SearchIndexOperation.UPSERT_CHUNK,
            collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS,
            physical_collection="case_attachment_chunks_test_v1",
            source_id=source.source_id,
            source_version_id=version.source_version_id,
            chunk_id=child.chunk_id,
            expected_content_hash=child.search_text_hash,
            embedding_config_version="embedding-eval-v1",
            retrieval_config_version="projection-eval-v1",
            lease_owner="worker-test",
            lease_token=uuid4(),
            lease_expires_at=datetime(2026, 8, 17, tzinfo=UTC),
            version=2,
        )


@pytest.mark.asyncio
async def test_loader_hydrates_only_the_current_active_authoritative_child() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        job = await _seed(factory)
        projection = await PostgresChunkProjectionLoader(factory).load_projection(job=job)

        assert projection.child_chunk_id == str(job.chunk_id)
        assert projection.content_hash == job.expected_content_hash
    finally:
        await engine.dispose()


async def _seed_official(
    factory: async_sessionmaker[AsyncSession],
) -> ClaimedSearchIndexJob:
    async with factory() as session, session.begin():
        source_id = uuid4()
        allowlist = OfficialSourceAllowlist(
            source_id=source_id,
            authority="ASIC",
            jurisdiction="AU",
            lifecycle_status="active",
            version=1,
        )
        source = EvidenceSource(
            source_id=source_id,
            scope_kind=KnowledgeScopeKind.PLATFORM.value,
            tenant_id=None,
            case_id=None,
            source_kind="official_regulator",
            source_role="official_regulator",
            lifecycle_status="active",
            created_by_type="system",
        )
        session.add_all((allowlist, source))
        await session.flush()
        version = EvidenceSourceVersion(
            scope_kind=KnowledgeScopeKind.PLATFORM.value,
            tenant_id=None,
            source_id=source_id,
            version_number=1,
            sanitized_checksum="a" * 64,
            processing_status="ready",
        )
        session.add(version)
        await session.flush()
        child = SourceChunk(
            scope_kind=KnowledgeScopeKind.PLATFORM.value,
            tenant_id=None,
            case_id=None,
            source_id=source_id,
            source_version_id=version.source_version_id,
            chunk_kind="child",
            parent_chunk_id=uuid4(),
            ordinal=1,
            canonical_text="official policy child",
            search_text="official policy child",
            canonical_text_hash="b" * 64,
            search_text_hash="c" * 64,
            token_count=3,
            first_page_number=1,
            last_page_number=1,
            extraction_quality="normal",
            chunk_config_version="chunk-eval-v1",
            search_projection_config_version="projection-eval-v1",
        )
        snapshot = OfficialSnapshot(
            source_id=source_id,
            source_version_id=version.source_version_id,
            authority="ASIC",
            jurisdiction="AU",
            snapshot_version=1,
            effective_from=datetime(2026, 1, 1, tzinfo=UTC).date(),
            sanitized_object_ref="sanitized/official-policy.pdf",
            approval_status="approved",
            activation_status="pending_index",
            content_hash="d" * 64,
        )
        session.add_all((child, snapshot))
        await session.flush()
        session.add(
            OfficialSnapshotLifecycleState(
                snapshot_id=snapshot.snapshot_id,
                source_id=source_id,
                source_version_id=version.source_version_id,
                approval_status="approved",
                activation_status="pending_index",
                version=1,
            )
        )
        return ClaimedSearchIndexJob(
            job_id=uuid4(),
            scope_kind=KnowledgeScopeKind.PLATFORM,
            tenant_id=None,
            operation=SearchIndexOperation.UPSERT_CHUNK,
            collection_family=SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS,
            physical_collection="official_policy_chunks_test_v1",
            source_id=source_id,
            source_version_id=version.source_version_id,
            chunk_id=child.chunk_id,
            expected_content_hash=child.search_text_hash,
            embedding_config_version="embedding-eval-v1",
            retrieval_config_version="projection-eval-v1",
            lease_owner="worker-test",
            lease_token=uuid4(),
            lease_expires_at=datetime(2026, 8, 17, tzinfo=UTC),
            version=2,
        )


@pytest.mark.asyncio
async def test_loader_hydrates_only_a_platform_scoped_active_official_policy_child() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        job = await _seed_official(factory)
        projection = await PostgresChunkProjectionLoader(factory).load_projection(job=job)

        assert isinstance(projection, OfficialPolicyProjection)
        assert projection.source_id == str(job.source_id)
        assert projection.source_version_id == str(job.source_version_id)
        assert projection.official_policy_id
        assert not hasattr(projection, "tenant_id")
        assert not hasattr(projection, "case_id")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_official_loader_rejects_any_tenant_scope() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        job = await _seed_official(factory)
        invalid = job.model_copy(
            update={"scope_kind": KnowledgeScopeKind.TENANT, "tenant_id": uuid4()}
        )
        with pytest.raises(IndexProjectionUnavailable, match="official_policy_requires_platform_scope"):
            await PostgresChunkProjectionLoader(factory).load_projection(job=invalid)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_loader_rejects_a_stale_attachment_version() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        job = await _seed(factory)
        async with factory() as session, session.begin():
            await session.execute(
                update(CaseAttachment)
                .where(CaseAttachment.source_id == job.source_id)
                .values(pending_source_version_id=uuid4())
            )

        with pytest.raises(IndexProjectionUnavailable, match="authoritative_chunk_unavailable"):
            await PostgresChunkProjectionLoader(factory).load_projection(job=job)
    finally:
        await engine.dispose()
