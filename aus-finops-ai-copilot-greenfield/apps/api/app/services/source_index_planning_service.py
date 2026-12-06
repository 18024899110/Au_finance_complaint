"""Atomically persist authoritative chunks and their durable Milvus work."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.elements import ColumnElement

from apps.api.app.domain.search_index.idempotency import build_search_index_idempotency_key
from apps.api.app.models.attachment import CaseAttachment, SourceChunk, SourceChunkRelation
from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotLifecycleState,
    OfficialSourceAllowlist,
)
from apps.api.app.models.policy import PolicyVersionLifecycleState
from apps.api.app.models.search_index import SearchIndexJob, SourceIndexManifest
from packages.ingestion.parent_child_chunker import ChunkSet
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.search_index_types import SearchCollectionFamily, SearchIndexOperation


class SourceIndexPlanningConflict(ValueError):
    """The requested authoritative source version is not eligible for index planning."""


@dataclass(frozen=True, slots=True)
class SourceIndexPlanningRequest:
    tenant_id: UUID | None
    case_id: UUID | None
    attachment_id: UUID | None
    source_id: UUID
    source_version_id: UUID
    chunks: ChunkSet
    collection_family: SearchCollectionFamily
    physical_collection: str
    embedding_config_version: str
    retrieval_config_version: str
    chunk_config_version: str
    scope_kind: KnowledgeScopeKind = KnowledgeScopeKind.TENANT


@dataclass(frozen=True, slots=True)
class SourceIndexPlanningResult:
    manifest_id: UUID
    job_ids: tuple[UUID, ...]


class SourceIndexPlanningService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：生成后续执行所需的计划，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 SourceIndexPlanningResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def plan(self, *, request: SourceIndexPlanningRequest) -> SourceIndexPlanningResult:
        async with self._session.begin():
            return await self.plan_in_transaction(request=request)

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：生成后续执行所需的计划，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 SourceIndexPlanningResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def plan_in_transaction(
        self, *, request: SourceIndexPlanningRequest
    ) -> SourceIndexPlanningResult:
        """Plan index work inside the caller's already-open business transaction."""

        await self._validate_source(request=request)
        existing = await self._existing_result(request=request)
        if existing is not None:
            return existing
        await self._persist_chunks(request=request)
        manifest = SourceIndexManifest(
                scope_kind=request.scope_kind.value,
                tenant_id=request.tenant_id,
                source_id=request.source_id,
                source_version_id=request.source_version_id,
                expected_child_count=len(request.chunks.children),
                aggregate_identity_hash=_identity_hash(request=request),
                aggregate_content_hash=_content_hash(request=request),
                collection_family=request.collection_family.value,
                physical_collection=request.physical_collection,
                embedding_config_version=request.embedding_config_version,
                retrieval_config_version=request.retrieval_config_version,
        )
        self._session.add(manifest)
        await self._session.flush()
        jobs = [self._chunk_job(request=request, child_id=child.chunk_id) for child in request.chunks.children]
        jobs.append(self._reconcile_job(request=request, manifest=manifest))
        self._session.add_all(jobs)
        await self._session.flush()
        self._session.add_all(
            OutboxEvent(
                scope_kind=request.scope_kind.value,
                tenant_id=request.tenant_id,
                event_type="search.index.requested",
                reference_type="search_index_job",
                reference_id=job.job_id,
                routing_key="milvus_index",
                idempotency_key=f"search.index.requested:{job.job_id}",
            )
            for job in jobs
            if job.operation == SearchIndexOperation.UPSERT_CHUNK.value
        )
        return SourceIndexPlanningResult(
            manifest_id=manifest.manifest_id,
            job_ids=tuple(job.job_id for job in _ordered_jobs(jobs)),
        )

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 SourceIndexPlanningResult | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _existing_result(
        self, *, request: SourceIndexPlanningRequest
    ) -> SourceIndexPlanningResult | None:
        manifest = await self._session.scalar(
            select(SourceIndexManifest)
            .where(
                SourceIndexManifest.scope_kind == request.scope_kind.value,
                _tenant_matches(SourceIndexManifest.tenant_id, request.tenant_id),
                SourceIndexManifest.source_version_id == request.source_version_id,
                SourceIndexManifest.physical_collection == request.physical_collection,
                SourceIndexManifest.embedding_config_version == request.embedding_config_version,
                SourceIndexManifest.retrieval_config_version == request.retrieval_config_version,
                SourceIndexManifest.is_active.is_(True),
            )
            .with_for_update()
        )
        if manifest is None:
            return None
        jobs = await self._session.scalars(
            select(SearchIndexJob.job_id)
            .where(
                SearchIndexJob.scope_kind == request.scope_kind.value,
                _tenant_matches(SearchIndexJob.tenant_id, request.tenant_id),
                SearchIndexJob.source_version_id == request.source_version_id,
                SearchIndexJob.physical_collection == request.physical_collection,
                SearchIndexJob.embedding_config_version == request.embedding_config_version,
                SearchIndexJob.retrieval_config_version == request.retrieval_config_version,
            )
            .order_by(
                case((SearchIndexJob.operation == SearchIndexOperation.UPSERT_CHUNK.value, 0), else_=1),
                SearchIndexJob.chunk_id,
                SearchIndexJob.job_id,
            )
        )
        return SourceIndexPlanningResult(manifest_id=manifest.manifest_id, job_ids=tuple(jobs.all()))

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：验证输入和业务约束，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _validate_source(self, *, request: SourceIndexPlanningRequest) -> None:
        if request.scope_kind is KnowledgeScopeKind.PLATFORM:
            await self._validate_official_policy_source(request=request)
            return
        if request.tenant_id is None:
            raise SourceIndexPlanningConflict("tenant scope requires tenant_id")
        if request.case_id is None:
            await self._validate_tenant_policy_source(request=request)
            return
        await self._validate_case_attachment_source(request=request)

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：验证输入和业务约束，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _validate_case_attachment_source(self, *, request: SourceIndexPlanningRequest) -> None:
        if (
            request.scope_kind is not KnowledgeScopeKind.TENANT
            or request.tenant_id is None
            or request.case_id is None
            or request.attachment_id is None
            or request.collection_family is not SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS
        ):
            raise SourceIndexPlanningConflict("Case attachment indexing requires its own collection")
        source = await self._session.scalar(
            select(EvidenceSource)
            .where(
                EvidenceSource.scope_kind == KnowledgeScopeKind.TENANT.value,
                EvidenceSource.tenant_id == request.tenant_id,
                EvidenceSource.source_id == request.source_id,
                EvidenceSource.case_id == request.case_id,
            )
            .with_for_update()
        )
        attachment = await self._session.scalar(
            select(CaseAttachment)
            .where(
                CaseAttachment.tenant_id == request.tenant_id,
                CaseAttachment.case_id == request.case_id,
                CaseAttachment.attachment_id == request.attachment_id,
                CaseAttachment.source_id == request.source_id,
                CaseAttachment.pending_source_version_id == request.source_version_id,
                CaseAttachment.lifecycle_status == "active",
                CaseAttachment.processing_status == "indexing",
            )
            .with_for_update()
        )
        version = await self._session.scalar(
            select(EvidenceSourceVersion)
            .where(
                EvidenceSourceVersion.scope_kind == KnowledgeScopeKind.TENANT.value,
                EvidenceSourceVersion.tenant_id == request.tenant_id,
                EvidenceSourceVersion.source_id == request.source_id,
                EvidenceSourceVersion.source_version_id == request.source_version_id,
                EvidenceSourceVersion.sanitized_checksum.is_not(None),
            )
            .with_for_update()
        )
        if (
            source is None
            or source.lifecycle_status != "active"
            or version is None
            or attachment is None
            or not request.chunks.children
        ):
            raise SourceIndexPlanningConflict("source must have sanitized searchable child chunks")

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：验证输入和业务约束，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _validate_tenant_policy_source(self, *, request: SourceIndexPlanningRequest) -> None:
        if (
            request.scope_kind is not KnowledgeScopeKind.TENANT
            or request.tenant_id is None
            or request.case_id is not None
            or request.attachment_id is not None
            or request.collection_family is not SearchCollectionFamily.TENANT_POLICY_CHUNKS
        ):
            raise SourceIndexPlanningConflict("Tenant policy indexing requires its own collection")
        source = await self._session.scalar(
            select(EvidenceSource)
            .where(
                EvidenceSource.scope_kind == KnowledgeScopeKind.TENANT.value,
                EvidenceSource.tenant_id == request.tenant_id,
                EvidenceSource.source_id == request.source_id,
                EvidenceSource.case_id.is_(None),
                EvidenceSource.source_kind == "tenant_policy",
                EvidenceSource.lifecycle_status == "active",
            )
            .with_for_update()
        )
        source_version = await self._session.scalar(
            select(EvidenceSourceVersion)
            .where(
                EvidenceSourceVersion.scope_kind == KnowledgeScopeKind.TENANT.value,
                EvidenceSourceVersion.tenant_id == request.tenant_id,
                EvidenceSourceVersion.source_id == request.source_id,
                EvidenceSourceVersion.source_version_id == request.source_version_id,
                EvidenceSourceVersion.sanitized_checksum.is_not(None),
                EvidenceSourceVersion.processing_status.in_(("ready", "ready_with_warning")),
            )
            .with_for_update()
        )
        policy_state = await self._session.scalar(
            select(PolicyVersionLifecycleState)
            .where(
                PolicyVersionLifecycleState.tenant_id == request.tenant_id,
                PolicyVersionLifecycleState.source_version_id == request.source_version_id,
                PolicyVersionLifecycleState.approval_status == "approved",
                PolicyVersionLifecycleState.activation_status == "pending_index",
            )
            .with_for_update()
        )
        if source is None or source_version is None or policy_state is None or not request.chunks.children:
            raise SourceIndexPlanningConflict("policy must be approved and safely processed before indexing")

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：验证输入和业务约束，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _validate_official_policy_source(self, *, request: SourceIndexPlanningRequest) -> None:
        if (
            request.tenant_id is not None
            or request.case_id is not None
            or request.attachment_id is not None
            or request.collection_family is not SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS
        ):
            raise SourceIndexPlanningConflict("official policy indexing requires platform scope")
        source = await self._session.scalar(
            select(EvidenceSource)
            .where(
                EvidenceSource.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                EvidenceSource.tenant_id.is_(None),
                EvidenceSource.source_id == request.source_id,
                EvidenceSource.case_id.is_(None),
                EvidenceSource.source_kind == "official_regulator",
                EvidenceSource.lifecycle_status == "active",
            )
            .with_for_update()
        )
        source_version = await self._session.scalar(
            select(EvidenceSourceVersion)
            .where(
                EvidenceSourceVersion.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                EvidenceSourceVersion.tenant_id.is_(None),
                EvidenceSourceVersion.source_id == request.source_id,
                EvidenceSourceVersion.source_version_id == request.source_version_id,
                EvidenceSourceVersion.sanitized_checksum.is_not(None),
                EvidenceSourceVersion.processing_status.in_(("ready", "ready_with_warning")),
            )
            .with_for_update()
        )
        snapshot = await self._session.scalar(
            select(OfficialSnapshot)
            .join(
                OfficialSnapshotLifecycleState,
                OfficialSnapshotLifecycleState.snapshot_id == OfficialSnapshot.snapshot_id,
            )
            .join(OfficialSourceAllowlist, OfficialSourceAllowlist.source_id == OfficialSnapshot.source_id)
            .where(
                OfficialSnapshot.source_id == request.source_id,
                OfficialSnapshot.source_version_id == request.source_version_id,
                OfficialSnapshotLifecycleState.approval_status == "approved",
                OfficialSnapshotLifecycleState.activation_status == "pending_index",
                OfficialSourceAllowlist.lifecycle_status == "active",
            )
            .with_for_update()
        )
        if source is None or source_version is None or snapshot is None or not request.chunks.children:
            raise SourceIndexPlanningConflict("official snapshot must be approved and safely processed")

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _persist_chunks(self, *, request: SourceIndexPlanningRequest) -> None:
        self._session.add_all(
            SourceChunk(
                chunk_id=parent.chunk_id,
                scope_kind=request.scope_kind.value,
                tenant_id=request.tenant_id,
                case_id=request.case_id,
                source_id=request.source_id,
                source_version_id=request.source_version_id,
                chunk_kind="parent",
                parent_chunk_id=None,
                ordinal=parent.ordinal,
                canonical_text=parent.canonical_text,
                search_text=parent.search_text,
                canonical_text_hash=_text_hash(parent.canonical_text),
                search_text_hash=_text_hash(parent.search_text),
                token_count=parent.token_count,
                first_page_number=parent.first_page_number,
                last_page_number=parent.last_page_number,
                locator=parent.locator,
                extraction_quality=parent.extraction_quality.value,
                chunk_config_version=request.chunk_config_version,
                search_projection_config_version=request.retrieval_config_version,
            )
            for parent in request.chunks.parents
        )
        await self._session.flush()
        self._session.add_all(
            SourceChunk(
                chunk_id=child.chunk_id,
                scope_kind=request.scope_kind.value,
                tenant_id=request.tenant_id,
                case_id=request.case_id,
                source_id=request.source_id,
                source_version_id=request.source_version_id,
                chunk_kind="child",
                parent_chunk_id=child.parent_chunk_id,
                ordinal=child.ordinal,
                canonical_text=child.canonical_text,
                search_text=child.search_text,
                canonical_text_hash=_text_hash(child.canonical_text),
                search_text_hash=_text_hash(child.search_text),
                token_count=child.token_count,
                first_page_number=child.first_page_number,
                last_page_number=child.last_page_number,
                locator=child.locator,
                extraction_quality=child.extraction_quality.value,
                chunk_config_version=request.chunk_config_version,
                search_projection_config_version=request.retrieval_config_version,
            )
            for child in request.chunks.children
        )
        await self._session.flush()
        self._session.add_all(
            SourceChunkRelation(
                scope_kind=request.scope_kind.value,
                tenant_id=request.tenant_id,
                source_version_id=request.source_version_id,
                from_chunk_id=child.parent_chunk_id,
                to_chunk_id=child.chunk_id,
                relation_type="parent_of",
            )
            for child in request.chunks.children
        )

    # 1. 输入：调用方传入的 self、request、child_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchIndexJob；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _chunk_job(self, *, request: SourceIndexPlanningRequest, child_id: UUID) -> SearchIndexJob:
        return SearchIndexJob(
            scope_kind=request.scope_kind.value,
            tenant_id=request.tenant_id,
            operation=SearchIndexOperation.UPSERT_CHUNK.value,
            collection_family=request.collection_family.value,
            physical_collection=request.physical_collection,
            source_id=request.source_id,
            source_version_id=request.source_version_id,
            chunk_id=child_id,
            expected_content_hash=_child_hash(request=request, child_id=child_id),
            embedding_config_version=request.embedding_config_version,
            retrieval_config_version=request.retrieval_config_version,
            idempotency_key=build_search_index_idempotency_key(
                operation=SearchIndexOperation.UPSERT_CHUNK,
                collection_family=request.collection_family,
                physical_collection=request.physical_collection,
                source_version_id=request.source_version_id,
                chunk_id=child_id,
                embedding_config_version=request.embedding_config_version,
                retrieval_config_version=request.retrieval_config_version,
            ),
        )

    # 1. 输入：调用方传入的 self、request、manifest。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SourceIndexPlanningService 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchIndexJob；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _reconcile_job(
        self, *, request: SourceIndexPlanningRequest, manifest: SourceIndexManifest
    ) -> SearchIndexJob:
        return SearchIndexJob(
            scope_kind=request.scope_kind.value,
            tenant_id=request.tenant_id,
            operation=SearchIndexOperation.RECONCILE_SOURCE.value,
            collection_family=request.collection_family.value,
            physical_collection=request.physical_collection,
            source_id=request.source_id,
            source_version_id=request.source_version_id,
            chunk_id=None,
            expected_content_hash=manifest.aggregate_content_hash,
            embedding_config_version=request.embedding_config_version,
            retrieval_config_version=request.retrieval_config_version,
            idempotency_key=build_search_index_idempotency_key(
                operation=SearchIndexOperation.RECONCILE_SOURCE,
                collection_family=request.collection_family,
                physical_collection=request.physical_collection,
                source_version_id=request.source_version_id,
                chunk_id=None,
                embedding_config_version=request.embedding_config_version,
                retrieval_config_version=request.retrieval_config_version,
            ),
        )


# 1. 输入：调用方传入的 text。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# 1. 输入：调用方传入的 request。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _identity_hash(*, request: SourceIndexPlanningRequest) -> str:
    payload = {
        "source_version_id": str(request.source_version_id),
        "chunk_ids": [str(child.chunk_id) for child in request.chunks.children],
        "chunk_config_version": request.chunk_config_version,
        "retrieval_config_version": request.retrieval_config_version,
    }
    return _text_hash(json.dumps(payload, sort_keys=True, separators=(",", ":")))


# 1. 输入：调用方传入的 request。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _content_hash(*, request: SourceIndexPlanningRequest) -> str:
    return _text_hash("".join(_text_hash(child.search_text) for child in request.chunks.children))


# 1. 输入：调用方传入的 request、child_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _child_hash(*, request: SourceIndexPlanningRequest, child_id: UUID) -> str:
    child = next(chunk for chunk in request.chunks.children if chunk.chunk_id == child_id)
    return _text_hash(child.search_text)


# 1. 输入：调用方传入的 column、tenant_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ColumnElement[bool]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _tenant_matches(
    column: ColumnElement[UUID | None] | InstrumentedAttribute[UUID | None],
    tenant_id: UUID | None,
) -> ColumnElement[bool]:
    return column.is_(None) if tenant_id is None else column == tenant_id


# 1. 输入：调用方传入的 jobs。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[SearchIndexJob]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _ordered_jobs(jobs: list[SearchIndexJob]) -> list[SearchIndexJob]:
    return sorted(
        jobs,
        key=lambda job: (
            job.operation != SearchIndexOperation.UPSERT_CHUNK.value,
            str(job.chunk_id or ""),
            str(job.job_id),
        ),
    )
