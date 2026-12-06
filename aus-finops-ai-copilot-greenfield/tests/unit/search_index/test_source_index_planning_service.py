from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import CaseAttachment, SourceChunk
from apps.api.app.models.conversation import Case, OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotLifecycleState,
    OfficialSourceAllowlist,
)
from apps.api.app.models.policy import (
    PolicyVersionLifecycleState,
    TenantPolicy,
    TenantPolicyVersion,
)
from apps.api.app.models.search_index import SearchIndexJob, SourceIndexManifest
from apps.api.app.models.security import Tenant
from apps.api.app.services.source_index_planning_service import (
    SourceIndexPlanningRequest,
    SourceIndexPlanningService,
)
from packages.ingestion.parent_child_chunker import ChildChunk, ChunkSet, ParentChunk
from packages.schemas.attachment_types import ExtractionQuality
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.search_index_types import SearchCollectionFamily


def _chunk_set() -> ChunkSet:
    parent_id = uuid4()
    return ChunkSet(
        parents=(
            ParentChunk(
                chunk_id=parent_id,
                ordinal=1,
                canonical_text="Parent context",
                search_text="Parent context",
                token_count=2,
                first_page_number=1,
                last_page_number=1,
                locator={"page_number": 1},
                extraction_quality=ExtractionQuality.NORMAL,
            ),
        ),
        children=(
            ChildChunk(
                chunk_id=uuid4(),
                parent_chunk_id=parent_id,
                ordinal=1,
                canonical_text="Child one",
                search_text="Child one",
                token_count=2,
                first_page_number=1,
                last_page_number=1,
                locator={"page_number": 1},
                extraction_quality=ExtractionQuality.NORMAL,
            ),
            ChildChunk(
                chunk_id=uuid4(),
                parent_chunk_id=parent_id,
                ordinal=2,
                canonical_text="Child two",
                search_text="Child two",
                token_count=2,
                first_page_number=1,
                last_page_number=1,
                locator={"page_number": 1},
                extraction_quality=ExtractionQuality.NORMAL,
            ),
        ),
    )


@pytest.mark.asyncio
async def test_planning_writes_chunks_jobs_manifest_and_outbox_once() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            tenant = Tenant()
            session.add(tenant)
            await session.flush()
            case = Case(tenant_id=tenant.tenant_id)
            session.add(case)
            await session.flush()
            source = EvidenceSource(
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_kind="attachment",
                source_role="attachment",
                created_by_type="system",
            )
            session.add(source)
            await session.flush()
            version = EvidenceSourceVersion(
                tenant_id=tenant.tenant_id,
                source_id=source.source_id,
                version_number=1,
                sanitized_checksum="a" * 64,
                processing_status="indexing",
            )
            session.add(version)
            await session.flush()
            attachment = CaseAttachment(
                attachment_id=uuid4(),
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_id=source.source_id,
                pending_source_version_id=version.source_version_id,
                processing_status="indexing",
                lifecycle_status="active",
                client_request_id=uuid4().hex,
            )
            session.add(attachment)
            await session.flush()
            await session.commit()
            request = SourceIndexPlanningRequest(
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                attachment_id=attachment.attachment_id,
                source_id=source.source_id,
                source_version_id=version.source_version_id,
                chunks=_chunk_set(),
                collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS,
                physical_collection="case_attachment_chunks_v1",
                embedding_config_version="embedding-eval-v1",
                retrieval_config_version="projection-eval-v1",
                chunk_config_version="chunking-eval-v1",
            )
            service = SourceIndexPlanningService(session)
            first = await service.plan(request=request)
            second = await service.plan(request=request)

            assert first == second
            assert await session.scalar(select(func.count()).select_from(SearchIndexJob)) == 3
            assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 2
            assert await session.scalar(select(func.count()).select_from(SourceIndexManifest)) == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_policy_planning_has_no_case_attachment_and_requires_approved_pending_index() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            tenant = Tenant()
            session.add(tenant)
            await session.flush()
            source = EvidenceSource(
                tenant_id=tenant.tenant_id,
                case_id=None,
                source_kind="tenant_policy",
                source_role="policy",
                created_by_type="human",
            )
            session.add(source)
            await session.flush()
            source_version = EvidenceSourceVersion(
                tenant_id=tenant.tenant_id,
                source_id=source.source_id,
                version_number=1,
                sanitized_checksum="b" * 64,
                processing_status="ready",
            )
            policy = TenantPolicy(
                tenant_id=tenant.tenant_id,
                title="Deposit policy",
                product_area="deposits",
                jurisdiction="AU",
                lifecycle_status="active",
                created_by=uuid4(),
                version=1,
            )
            session.add_all((source_version, policy))
            await session.flush()
            policy_version = TenantPolicyVersion(
                tenant_id=tenant.tenant_id,
                policy_id=policy.policy_id,
                source_id=source.source_id,
                source_version_id=source_version.source_version_id,
                version_number=1,
                effective_from=date(2026, 1, 1),
                approval_status="approved",
                activation_status="pending_index",
                content_hash="b" * 64,
            )
            session.add(policy_version)
            await session.flush()
            session.add(
                PolicyVersionLifecycleState(
                    policy_version_id=policy_version.policy_version_id,
                    tenant_id=tenant.tenant_id,
                    policy_id=policy.policy_id,
                    source_version_id=source_version.source_version_id,
                    approval_status="approved",
                    activation_status="pending_index",
                )
            )
            await session.commit()

            result = await SourceIndexPlanningService(session).plan(
                request=SourceIndexPlanningRequest(
                    tenant_id=tenant.tenant_id,
                    case_id=None,
                    attachment_id=None,
                    source_id=source.source_id,
                    source_version_id=source_version.source_version_id,
                    chunks=_chunk_set(),
                    collection_family=SearchCollectionFamily.TENANT_POLICY_CHUNKS,
                    physical_collection="tenant_policy_chunks_v1",
                    embedding_config_version="embedding-eval-v1",
                    retrieval_config_version="projection-eval-v1",
                    chunk_config_version="chunking-eval-v1",
                )
            )

            assert result.job_ids
            chunks = (await session.scalars(select(SourceChunk))).all()
            assert chunks and all(chunk.case_id is None for chunk in chunks)
            assert await session.scalar(select(func.count()).select_from(CaseAttachment)) == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_official_policy_planning_uses_platform_scope_without_a_tenant() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            source_id = uuid4()
            official_source = OfficialSourceAllowlist(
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
                created_by_type="system",
            )
            session.add_all((official_source, source))
            await session.flush()
            source_version = EvidenceSourceVersion(
                scope_kind=KnowledgeScopeKind.PLATFORM.value,
                tenant_id=None,
                source_id=source.source_id,
                version_number=1,
                sanitized_checksum="c" * 64,
                processing_status="ready",
            )
            session.add(source_version)
            await session.flush()
            snapshot = OfficialSnapshot(
                source_id=source.source_id,
                source_version_id=source_version.source_version_id,
                authority="ASIC",
                jurisdiction="AU",
                snapshot_version=1,
                effective_from=date(2026, 1, 1),
                sanitized_object_ref="official-snapshot-ref",
                approval_status="approved",
                activation_status="pending_index",
                content_hash="c" * 64,
            )
            session.add(snapshot)
            await session.flush()
            session.add(
                OfficialSnapshotLifecycleState(
                    snapshot_id=snapshot.snapshot_id,
                    source_id=source.source_id,
                    source_version_id=source_version.source_version_id,
                    approval_status="approved",
                    activation_status="pending_index",
                    version=1,
                )
            )
            await session.commit()

            result = await SourceIndexPlanningService(session).plan(
                request=SourceIndexPlanningRequest(
                    scope_kind=KnowledgeScopeKind.PLATFORM,
                    tenant_id=None,
                    case_id=None,
                    attachment_id=None,
                    source_id=source.source_id,
                    source_version_id=source_version.source_version_id,
                    chunks=_chunk_set(),
                    collection_family=SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS,
                    physical_collection="official_policy_chunks_v1",
                    embedding_config_version="embedding-eval-v1",
                    retrieval_config_version="projection-eval-v1",
                    chunk_config_version="chunking-eval-v1",
                )
            )

            assert result.job_ids
            jobs = (await session.scalars(select(SearchIndexJob))).all()
            assert jobs and all(job.scope_kind == "platform" and job.tenant_id is None for job in jobs)
            assert all(job.collection_family == "official_policy_chunks" for job in jobs)
            events = (await session.scalars(select(OutboxEvent))).all()
            assert events and all(event.scope_kind == "platform" and event.tenant_id is None for event in events)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scope_kind", "tenant_id", "collection_family"),
    (
        (KnowledgeScopeKind.PLATFORM, uuid4(), SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS),
        (KnowledgeScopeKind.PLATFORM, None, SearchCollectionFamily.TENANT_POLICY_CHUNKS),
        (KnowledgeScopeKind.TENANT, None, SearchCollectionFamily.TENANT_POLICY_CHUNKS),
        (KnowledgeScopeKind.TENANT, uuid4(), SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS),
    ),
)
async def test_invalid_scope_and_collection_combinations_are_rejected(
    scope_kind: KnowledgeScopeKind,
    tenant_id: UUID | None,
    collection_family: SearchCollectionFamily,
) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            with pytest.raises(ValueError):
                await SourceIndexPlanningService(session).plan(
                    request=SourceIndexPlanningRequest(
                        scope_kind=scope_kind,
                        tenant_id=tenant_id,
                        case_id=None,
                        attachment_id=None,
                        source_id=uuid4(),
                        source_version_id=uuid4(),
                        chunks=_chunk_set(),
                        collection_family=collection_family,
                        physical_collection="scope-rejection-test",
                        embedding_config_version="embedding-eval-v1",
                        retrieval_config_version="projection-eval-v1",
                        chunk_config_version="chunking-eval-v1",
                    )
                )
    finally:
        await engine.dispose()
