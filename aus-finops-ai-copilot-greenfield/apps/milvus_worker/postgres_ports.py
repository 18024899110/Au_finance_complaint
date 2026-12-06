"""Short-transaction PostgreSQL adapters for the dedicated Milvus Worker."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.elements import ColumnElement

from apps.api.app.models.attachment import CaseAttachment, SourceChunk
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.historical_experience import (
    ExperienceChunk,
    ExperienceVersionLifecycleState,
)
from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotLifecycleState,
    OfficialSourceAllowlist,
)
from apps.api.app.models.search_index import (
    SearchIndexJob,
    SearchIndexVerification,
    SourceIndexManifest,
)
from apps.api.app.repositories.search_index_job_repository import SearchIndexJobRepository
from apps.milvus_worker.experience_projection_builder import build_experience_projection
from apps.milvus_worker.job_runner import MilvusIndexProjection
from apps.milvus_worker.policy_projection_builder import build_official_policy_projection
from apps.milvus_worker.projection_builder import build_chunk_projection
from apps.milvus_worker.strong_verifier import verify_strong_readback
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.policy_types import (
    OfficialSnapshotRef,
    PolicyActivationStatus,
    PolicyApprovalStatus,
)
from packages.schemas.search_index_types import (
    ClaimedSearchIndexJob,
    SearchCollectionFamily,
    SearchIndexJobStatus,
    SearchIndexOperation,
)


class IndexProjectionUnavailable(RuntimeError):
    """A claimed job no longer points at an active authoritative Child chunk."""


class PostgresSearchIndexJobPort:
    """Give each CAS transition its own short database transaction."""

    # 1. 输入：调用方传入的 self、session_factory。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresSearchIndexJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    # 1. 输入：调用方传入的 self、job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 PostgresSearchIndexJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def claim(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> object:
        async with self._sessions() as session, session.begin():
            return await SearchIndexJobRepository(session).claim(
                job_id=job_id,
                worker_id=worker_id,
                lease_token=lease_token,
                now=now,
                lease_until=lease_until,
            )

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、now、lease_until。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresSearchIndexJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedSearchIndexJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def heartbeat(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedSearchIndexJob | None:
        async with self._sessions() as session, session.begin():
            return await SearchIndexJobRepository(session).heartbeat(
                job_id=job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
                now=now,
                lease_until=lease_until,
            )

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、verification_id、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresSearchIndexJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 object | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete_chunk_after_strong_readback(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        verification_id: UUID,
        now: datetime,
    ) -> object | None:
        async with self._sessions() as session, session.begin():
            return await SearchIndexJobRepository(session).complete_chunk_after_strong_readback(
                job_id=job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
                verification_id=verification_id,
                now=now,
            )

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、verification_ref、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresSearchIndexJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 object | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete_after_verification(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        verification_ref: UUID,
        now: datetime,
    ) -> object | None:
        async with self._sessions() as session, session.begin():
            return await SearchIndexJobRepository(session).complete_after_verification(
                job_id=job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
                verification_ref=verification_ref,
                now=now,
            )

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、verification_id、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresSearchIndexJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 object | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete_delete_after_strong_readback(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        verification_id: UUID,
        now: datetime,
    ) -> object | None:
        async with self._sessions() as session, session.begin():
            return await SearchIndexJobRepository(session).complete_delete_after_strong_readback(
                job_id=job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
                verification_id=verification_id,
                now=now,
            )

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresSearchIndexJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def retry_pending(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool:
        async with self._sessions() as session, session.begin():
            return await SearchIndexJobRepository(session).retry_pending(
                job_id=job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
                error_code=error_code,
                now=now,
            )


class PostgresChunkProjectionLoader:
    """Hydrate a collection-specific Child projection trusted by PostgreSQL."""

    # 1. 输入：调用方传入的 self、session_factory。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresChunkProjectionLoader 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PostgresChunkProjectionLoader 所属的业务约束。
    # 3. 输出：返回签名约定的 MilvusIndexProjection；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def load_projection(self, *, job: ClaimedSearchIndexJob) -> MilvusIndexProjection:
        if job.collection_family is SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS:
            return await self._load_case_attachment_projection(job=job)
        if job.collection_family is SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS:
            return await self._load_official_policy_projection(job=job)
        if job.collection_family is SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS:
            return await self._load_experience_projection(job=job)
        raise IndexProjectionUnavailable("unsupported_collection_family")

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PostgresChunkProjectionLoader 所属的业务约束。
    # 3. 输出：返回签名约定的 MilvusIndexProjection；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _load_experience_projection(
        self, *, job: ClaimedSearchIndexJob
    ) -> MilvusIndexProjection:
        if job.scope_kind is not KnowledgeScopeKind.TENANT or job.tenant_id is None:
            raise IndexProjectionUnavailable("experience_requires_tenant_scope")
        if job.chunk_id is None:
            raise IndexProjectionUnavailable("experience_job_requires_chunk_id")
        async with self._sessions() as session:
            row = await session.execute(
                select(ExperienceChunk, ExperienceVersionLifecycleState)
                .join(
                    ExperienceVersionLifecycleState,
                    ExperienceVersionLifecycleState.version_id == ExperienceChunk.version_id,
                )
                .where(
                    ExperienceChunk.tenant_id == job.tenant_id,
                    ExperienceChunk.version_id == job.source_version_id,
                    ExperienceChunk.chunk_id == job.chunk_id,
                    ExperienceChunk.chunk_kind == "child",
                    ExperienceVersionLifecycleState.tenant_id == job.tenant_id,
                    ExperienceVersionLifecycleState.lifecycle_status == "indexing_pending",
                )
            )
            selected = row.one_or_none()
        if selected is None:
            raise IndexProjectionUnavailable("authoritative_experience_chunk_unavailable")
        chunk, lifecycle = selected
        if chunk.content_hash != job.expected_content_hash:
            raise IndexProjectionUnavailable("content_hash_mismatch")
        return build_experience_projection(
            chunk=chunk,
            tenant_id=job.tenant_id,
            experience_id=job.source_id,
            lifecycle=lifecycle,
            embedding_config_version=job.embedding_config_version,
            retrieval_config_version=job.retrieval_config_version,
            processing_config_version=(
                f"{job.embedding_config_version}:{job.retrieval_config_version}"
            ),
        )

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PostgresChunkProjectionLoader 所属的业务约束。
    # 3. 输出：返回签名约定的 MilvusIndexProjection；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _load_case_attachment_projection(
        self, *, job: ClaimedSearchIndexJob
    ) -> MilvusIndexProjection:
        if job.scope_kind is not KnowledgeScopeKind.TENANT or job.tenant_id is None:
            raise IndexProjectionUnavailable("case_attachment_requires_tenant_scope")
        if job.chunk_id is None:
            raise IndexProjectionUnavailable("chunk_job_requires_chunk_id")
        async with self._sessions() as session:
            row = await session.execute(
                select(SourceChunk, CaseAttachment, EvidenceSourceVersion)
                .join(
                    EvidenceSource,
                    (EvidenceSource.tenant_id == SourceChunk.tenant_id)
                    & (EvidenceSource.source_id == SourceChunk.source_id),
                )
                .join(
                    EvidenceSourceVersion,
                    (EvidenceSourceVersion.tenant_id == SourceChunk.tenant_id)
                    & (EvidenceSourceVersion.source_id == SourceChunk.source_id)
                    & (EvidenceSourceVersion.source_version_id == SourceChunk.source_version_id),
                )
                .join(
                    CaseAttachment,
                    (CaseAttachment.tenant_id == SourceChunk.tenant_id)
                    & (CaseAttachment.case_id == SourceChunk.case_id)
                    & (CaseAttachment.source_id == SourceChunk.source_id)
                    & (
                        CaseAttachment.pending_source_version_id
                        == SourceChunk.source_version_id
                    ),
                )
                .where(
                    SourceChunk.scope_kind == KnowledgeScopeKind.TENANT.value,
                    SourceChunk.tenant_id == job.tenant_id,
                    SourceChunk.source_id == job.source_id,
                    SourceChunk.source_version_id == job.source_version_id,
                    SourceChunk.chunk_id == job.chunk_id,
                    SourceChunk.chunk_kind == "child",
                    SourceChunk.lifecycle_status == "active",
                    EvidenceSource.lifecycle_status == "active",
                    EvidenceSourceVersion.processing_status == "indexing",
                    EvidenceSourceVersion.sanitized_checksum.is_not(None),
                    CaseAttachment.lifecycle_status == "active",
                    CaseAttachment.processing_status == "indexing",
                )
            )
        selected = row.one_or_none()
        if selected is None:
            raise IndexProjectionUnavailable("authoritative_chunk_unavailable")
        chunk, attachment, source_version = selected
        if chunk.search_text_hash != job.expected_content_hash:
            raise IndexProjectionUnavailable("content_hash_mismatch")
        if chunk.search_projection_config_version != job.retrieval_config_version:
            raise IndexProjectionUnavailable("projection_config_mismatch")
        return build_chunk_projection(
            chunk=chunk,
            attachment_id=str(attachment.attachment_id),
            canonical_version=source_version.version_number,
            embedding_config_version=job.embedding_config_version,
            collection_family=job.collection_family,
        )

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PostgresChunkProjectionLoader 所属的业务约束。
    # 3. 输出：返回签名约定的 MilvusIndexProjection；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _load_official_policy_projection(
        self, *, job: ClaimedSearchIndexJob
    ) -> MilvusIndexProjection:
        if job.scope_kind is not KnowledgeScopeKind.PLATFORM or job.tenant_id is not None:
            raise IndexProjectionUnavailable("official_policy_requires_platform_scope")
        if job.chunk_id is None:
            raise IndexProjectionUnavailable("chunk_job_requires_chunk_id")
        async with self._sessions() as session:
            row = await session.execute(
                select(SourceChunk, OfficialSnapshot, OfficialSnapshotLifecycleState)
                .join(
                    EvidenceSource,
                    (EvidenceSource.source_id == SourceChunk.source_id)
                    & (EvidenceSource.scope_kind == SourceChunk.scope_kind)
                    & _tenant_equal(EvidenceSource.tenant_id, SourceChunk.tenant_id),
                )
                .join(
                    EvidenceSourceVersion,
                    (EvidenceSourceVersion.source_id == SourceChunk.source_id)
                    & (EvidenceSourceVersion.source_version_id == SourceChunk.source_version_id)
                    & (EvidenceSourceVersion.scope_kind == SourceChunk.scope_kind)
                    & _tenant_equal(EvidenceSourceVersion.tenant_id, SourceChunk.tenant_id),
                )
                .join(
                    OfficialSnapshot,
                    (OfficialSnapshot.source_id == SourceChunk.source_id)
                    & (OfficialSnapshot.source_version_id == SourceChunk.source_version_id),
                )
                .join(
                    OfficialSnapshotLifecycleState,
                    OfficialSnapshotLifecycleState.snapshot_id == OfficialSnapshot.snapshot_id,
                )
                .join(
                    OfficialSourceAllowlist,
                    OfficialSourceAllowlist.source_id == OfficialSnapshot.source_id,
                )
                .where(
                    SourceChunk.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                    SourceChunk.tenant_id.is_(None),
                    SourceChunk.case_id.is_(None),
                    SourceChunk.source_id == job.source_id,
                    SourceChunk.source_version_id == job.source_version_id,
                    SourceChunk.chunk_id == job.chunk_id,
                    SourceChunk.chunk_kind == "child",
                    SourceChunk.lifecycle_status == "active",
                    EvidenceSource.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                    EvidenceSource.tenant_id.is_(None),
                    EvidenceSource.case_id.is_(None),
                    EvidenceSource.source_kind == "official_regulator",
                    EvidenceSource.lifecycle_status == "active",
                    EvidenceSourceVersion.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                    EvidenceSourceVersion.tenant_id.is_(None),
                    EvidenceSourceVersion.processing_status.in_(("ready", "ready_with_warning")),
                    EvidenceSourceVersion.sanitized_checksum.is_not(None),
                    OfficialSnapshotLifecycleState.approval_status == "approved",
                    OfficialSnapshotLifecycleState.activation_status == "pending_index",
                    OfficialSourceAllowlist.lifecycle_status == "active",
                )
            )
            selected = row.one_or_none()
        if selected is None:
            raise IndexProjectionUnavailable("authoritative_official_policy_unavailable")
        chunk, snapshot, state = selected
        if chunk.search_text_hash != job.expected_content_hash:
            raise IndexProjectionUnavailable("content_hash_mismatch")
        if chunk.search_projection_config_version != job.retrieval_config_version:
            raise IndexProjectionUnavailable("projection_config_mismatch")
        return build_official_policy_projection(
            chunk=chunk,
            snapshot=_snapshot_ref(snapshot=snapshot, state=state),
            collection_family=job.collection_family,
            embedding_config_version=job.embedding_config_version,
            retrieval_config_version=job.retrieval_config_version,
            indexed_at=chunk.created_at,
        )


class PostgresVerificationStore:
    """Append one redacted Strong-readback observation per Worker attempt."""

    # 1. 输入：调用方传入的 self、session_factory。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresVerificationStore 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    # 1. 输入：调用方传入的 self、job_id、scope_kind、tenant_id、physical_collection、entity_id、expected_content_hash、observed_identity_hash、observed_projection_hash、consistency_level、status、observed_metadata。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 PostgresVerificationStore 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchIndexVerification；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def record(
        self,
        *,
        job_id: UUID,
        scope_kind: str,
        tenant_id: UUID | None,
        physical_collection: str,
        entity_id: str,
        expected_content_hash: str,
        observed_identity_hash: str,
        observed_projection_hash: str,
        consistency_level: str,
        status: str,
        observed_metadata: Mapping[str, object],
    ) -> SearchIndexVerification:
        async with self._sessions() as session, session.begin():
            record = SearchIndexVerification(
                job_id=job_id,
                scope_kind=scope_kind,
                tenant_id=tenant_id,
                physical_collection=physical_collection,
                entity_id=entity_id,
                expected_content_hash=expected_content_hash,
                observed_identity_hash=observed_identity_hash,
                observed_projection_hash=observed_projection_hash,
                consistency_level=consistency_level,
                status=status,
                observed_metadata=dict(observed_metadata),
            )
            session.add(record)
            await session.flush()
            return record


class StrongReadPort(Protocol):
    # 1. 输入：调用方传入的 self、physical_collection、entity_id。
    # 2. 逻辑：按受控条件查询数据，并遵守 StrongReadPort 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, object] | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def query_by_entity_id(
        self, *, physical_collection: str, entity_id: str
    ) -> dict[str, object] | None:
        raise NotImplementedError


class PostgresSourceReconciler:
    """Prove every authoritative Child exists before the attachment can become ready."""

    # 1. 输入：调用方传入的 self、session_factory、milvus、clock。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresSourceReconciler 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        milvus: StrongReadPort,
        clock: Callable[[], datetime],
    ) -> None:
        self._sessions = session_factory
        self._milvus = milvus
        self._clock = clock

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresSourceReconciler 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def reconcile(self, *, job: ClaimedSearchIndexJob) -> UUID:
        if job.operation is not SearchIndexOperation.RECONCILE_SOURCE:
            raise IndexProjectionUnavailable("reconciliation_job_required")
        projections = await self._load_completed_projections(job=job)
        for projection in projections:
            observed = await self._milvus.query_by_entity_id(
                physical_collection=job.physical_collection,
                entity_id=projection.entity_id,
            )
            if not verify_strong_readback(expected=projection, observed=observed or {}).verified:
                raise IndexProjectionUnavailable("source_reconciliation_strong_readback_failed")
        async with self._sessions() as session, session.begin():
            manifest = await session.scalar(
                select(SourceIndexManifest)
                .where(
                    SourceIndexManifest.scope_kind == job.scope_kind.value,
                    _tenant_matches(SourceIndexManifest.tenant_id, job.tenant_id),
                    SourceIndexManifest.source_id == job.source_id,
                    SourceIndexManifest.source_version_id == job.source_version_id,
                    SourceIndexManifest.physical_collection == job.physical_collection,
                    SourceIndexManifest.embedding_config_version == job.embedding_config_version,
                    SourceIndexManifest.retrieval_config_version == job.retrieval_config_version,
                    SourceIndexManifest.is_active.is_(True),
                )
                .with_for_update()
            )
            if manifest is None or manifest.expected_child_count != len(projections):
                raise IndexProjectionUnavailable("source_manifest_changed")
            manifest.staged_verified_count = len(projections)
            manifest.searchable_verified_count = len(projections)
            manifest.reconciliation_status = "complete"
            manifest.proof_at = self._clock()
            return manifest.manifest_id

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PostgresSourceReconciler 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[MilvusIndexProjection, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _load_completed_projections(
        self, *, job: ClaimedSearchIndexJob
    ) -> tuple[MilvusIndexProjection, ...]:
        if job.collection_family is SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS:
            return await self._load_completed_case_attachment_projections(job=job)
        if job.collection_family is SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS:
            return await self._load_completed_official_policy_projections(job=job)
        if job.collection_family is SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS:
            return await self._load_completed_experience_projections(job=job)
        raise IndexProjectionUnavailable("unsupported_collection_family")

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PostgresSourceReconciler 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[MilvusIndexProjection, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _load_completed_experience_projections(
        self, *, job: ClaimedSearchIndexJob
    ) -> tuple[MilvusIndexProjection, ...]:
        if job.scope_kind is not KnowledgeScopeKind.TENANT or job.tenant_id is None:
            raise IndexProjectionUnavailable("experience_requires_tenant_scope")
        async with self._sessions() as session:
            rows = await session.execute(
                select(SearchIndexJob, ExperienceChunk, ExperienceVersionLifecycleState)
                .join(
                    ExperienceChunk,
                    (ExperienceChunk.tenant_id == SearchIndexJob.tenant_id)
                    & (ExperienceChunk.version_id == SearchIndexJob.source_version_id)
                    & (ExperienceChunk.chunk_id == SearchIndexJob.chunk_id),
                )
                .join(
                    ExperienceVersionLifecycleState,
                    (ExperienceVersionLifecycleState.tenant_id == SearchIndexJob.tenant_id)
                    & (ExperienceVersionLifecycleState.version_id == SearchIndexJob.source_version_id),
                )
                .where(
                    SearchIndexJob.scope_kind == KnowledgeScopeKind.TENANT.value,
                    SearchIndexJob.tenant_id == job.tenant_id,
                    SearchIndexJob.source_id == job.source_id,
                    SearchIndexJob.source_version_id == job.source_version_id,
                    SearchIndexJob.collection_family == SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value,
                    SearchIndexJob.physical_collection == job.physical_collection,
                    SearchIndexJob.embedding_config_version == job.embedding_config_version,
                    SearchIndexJob.retrieval_config_version == job.retrieval_config_version,
                    SearchIndexJob.operation == SearchIndexOperation.UPSERT_CHUNK.value,
                    SearchIndexJob.status == SearchIndexJobStatus.COMPLETED.value,
                    ExperienceChunk.chunk_kind == "child",
                    ExperienceVersionLifecycleState.lifecycle_status == "indexing_pending",
                )
                .order_by(SearchIndexJob.chunk_id)
            )
        projections = tuple(
            build_experience_projection(
                chunk=chunk,
                tenant_id=job.tenant_id,
                experience_id=index_job.source_id,
                lifecycle=lifecycle,
                embedding_config_version=index_job.embedding_config_version,
                retrieval_config_version=index_job.retrieval_config_version,
                processing_config_version=(
                    f"{index_job.embedding_config_version}:{index_job.retrieval_config_version}"
                ),
            )
            for index_job, chunk, lifecycle in rows.tuples()
            if chunk.content_hash == index_job.expected_content_hash
        )
        if not projections:
            raise IndexProjectionUnavailable("no_completed_experience_projections")
        return projections

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PostgresSourceReconciler 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[MilvusIndexProjection, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _load_completed_case_attachment_projections(
        self, *, job: ClaimedSearchIndexJob
    ) -> tuple[MilvusIndexProjection, ...]:
        if job.scope_kind is not KnowledgeScopeKind.TENANT or job.tenant_id is None:
            raise IndexProjectionUnavailable("case_attachment_requires_tenant_scope")
        async with self._sessions() as session:
            rows = await session.execute(
                select(SearchIndexJob, SourceChunk, CaseAttachment, EvidenceSourceVersion)
                .join(
                    SourceChunk,
                    (SourceChunk.scope_kind == SearchIndexJob.scope_kind)
                    & _tenant_equal(SourceChunk.tenant_id, SearchIndexJob.tenant_id)
                    & (SourceChunk.source_id == SearchIndexJob.source_id)
                    & (SourceChunk.source_version_id == SearchIndexJob.source_version_id)
                    & (SourceChunk.chunk_id == SearchIndexJob.chunk_id),
                )
                .join(
                    CaseAttachment,
                    (CaseAttachment.tenant_id == SourceChunk.tenant_id)
                    & (CaseAttachment.case_id == SourceChunk.case_id)
                    & (CaseAttachment.source_id == SourceChunk.source_id)
                    & (CaseAttachment.pending_source_version_id == SourceChunk.source_version_id),
                )
                .join(
                    EvidenceSourceVersion,
                    (EvidenceSourceVersion.tenant_id == SourceChunk.tenant_id)
                    & (EvidenceSourceVersion.source_id == SourceChunk.source_id)
                    & (EvidenceSourceVersion.source_version_id == SourceChunk.source_version_id),
                )
                .where(
                    SearchIndexJob.scope_kind == KnowledgeScopeKind.TENANT.value,
                    _tenant_matches(SearchIndexJob.tenant_id, job.tenant_id),
                    SearchIndexJob.source_id == job.source_id,
                    SearchIndexJob.source_version_id == job.source_version_id,
                    SearchIndexJob.physical_collection == job.physical_collection,
                    SearchIndexJob.embedding_config_version == job.embedding_config_version,
                    SearchIndexJob.retrieval_config_version == job.retrieval_config_version,
                    SearchIndexJob.operation == SearchIndexOperation.UPSERT_CHUNK.value,
                    SearchIndexJob.status == SearchIndexJobStatus.COMPLETED.value,
                    SourceChunk.chunk_kind == "child",
                    SourceChunk.lifecycle_status == "active",
                )
                .order_by(SearchIndexJob.chunk_id)
            )
        projections = tuple(
            build_chunk_projection(
                chunk=chunk,
                attachment_id=str(attachment.attachment_id),
                canonical_version=source_version.version_number,
                embedding_config_version=index_job.embedding_config_version,
                collection_family=SearchCollectionFamily(index_job.collection_family),
            )
            for index_job, chunk, attachment, source_version in rows.tuples()
            if chunk.search_text_hash == index_job.expected_content_hash
            and chunk.search_projection_config_version == index_job.retrieval_config_version
        )
        if not projections:
            raise IndexProjectionUnavailable("no_completed_child_projections")
        return projections

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PostgresSourceReconciler 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[MilvusIndexProjection, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _load_completed_official_policy_projections(
        self, *, job: ClaimedSearchIndexJob
    ) -> tuple[MilvusIndexProjection, ...]:
        if job.scope_kind is not KnowledgeScopeKind.PLATFORM or job.tenant_id is not None:
            raise IndexProjectionUnavailable("official_policy_requires_platform_scope")
        async with self._sessions() as session:
            rows = await session.execute(
            select(SearchIndexJob, SourceChunk, OfficialSnapshot, OfficialSnapshotLifecycleState)
                .join(
                    SourceChunk,
                    (SourceChunk.scope_kind == SearchIndexJob.scope_kind)
                    & _tenant_equal(SourceChunk.tenant_id, SearchIndexJob.tenant_id)
                    & (SourceChunk.source_id == SearchIndexJob.source_id)
                    & (SourceChunk.source_version_id == SearchIndexJob.source_version_id)
                    & (SourceChunk.chunk_id == SearchIndexJob.chunk_id),
                )
                .join(
                    EvidenceSource,
                    (EvidenceSource.source_id == SourceChunk.source_id)
                    & (EvidenceSource.scope_kind == SourceChunk.scope_kind)
                    & _tenant_equal(EvidenceSource.tenant_id, SourceChunk.tenant_id),
                )
                .join(
                    EvidenceSourceVersion,
                    (EvidenceSourceVersion.source_id == SourceChunk.source_id)
                    & (EvidenceSourceVersion.source_version_id == SourceChunk.source_version_id)
                    & (EvidenceSourceVersion.scope_kind == SourceChunk.scope_kind)
                    & _tenant_equal(EvidenceSourceVersion.tenant_id, SourceChunk.tenant_id),
                )
                .join(
                    OfficialSnapshot,
                    (OfficialSnapshot.source_id == SourceChunk.source_id)
                    & (OfficialSnapshot.source_version_id == SourceChunk.source_version_id),
                )
                .join(
                    OfficialSnapshotLifecycleState,
                    OfficialSnapshotLifecycleState.snapshot_id == OfficialSnapshot.snapshot_id,
                )
                .join(
                    OfficialSourceAllowlist,
                    OfficialSourceAllowlist.source_id == OfficialSnapshot.source_id,
                )
                .where(
                    SearchIndexJob.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                    SearchIndexJob.tenant_id.is_(None),
                    SearchIndexJob.source_id == job.source_id,
                    SearchIndexJob.source_version_id == job.source_version_id,
                    SearchIndexJob.physical_collection == job.physical_collection,
                    SearchIndexJob.embedding_config_version == job.embedding_config_version,
                    SearchIndexJob.retrieval_config_version == job.retrieval_config_version,
                    SearchIndexJob.operation == SearchIndexOperation.UPSERT_CHUNK.value,
                    SearchIndexJob.status == SearchIndexJobStatus.COMPLETED.value,
                    SourceChunk.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                    SourceChunk.tenant_id.is_(None),
                    SourceChunk.case_id.is_(None),
                    SourceChunk.chunk_kind == "child",
                    SourceChunk.lifecycle_status == "active",
                    EvidenceSource.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                    EvidenceSource.tenant_id.is_(None),
                    EvidenceSource.case_id.is_(None),
                    EvidenceSource.source_kind == "official_regulator",
                    EvidenceSource.lifecycle_status == "active",
                    EvidenceSourceVersion.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                    EvidenceSourceVersion.tenant_id.is_(None),
                    EvidenceSourceVersion.processing_status.in_(("ready", "ready_with_warning")),
                    EvidenceSourceVersion.sanitized_checksum.is_not(None),
                    OfficialSnapshotLifecycleState.approval_status == "approved",
                    OfficialSnapshotLifecycleState.activation_status == "pending_index",
                    OfficialSourceAllowlist.lifecycle_status == "active",
                )
                .order_by(SearchIndexJob.chunk_id)
            )
        projections = tuple(
            build_official_policy_projection(
                chunk=chunk,
                snapshot=_snapshot_ref(snapshot=snapshot, state=state),
                collection_family=job.collection_family,
                embedding_config_version=index_job.embedding_config_version,
                retrieval_config_version=index_job.retrieval_config_version,
                indexed_at=chunk.created_at,
            )
            for index_job, chunk, snapshot, state in rows.tuples()
            if chunk.search_text_hash == index_job.expected_content_hash
            and chunk.search_projection_config_version == index_job.retrieval_config_version
        )
        if not projections:
            raise IndexProjectionUnavailable("no_completed_child_projections")
        return projections


# 1. 输入：调用方传入的 snapshot、state。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialSnapshotRef；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _snapshot_ref(
    *, snapshot: OfficialSnapshot, state: OfficialSnapshotLifecycleState
) -> OfficialSnapshotRef:
    return OfficialSnapshotRef(
        snapshot_id=snapshot.snapshot_id,
        source_id=snapshot.source_id,
        source_version_id=snapshot.source_version_id,
        authority=snapshot.authority,
        jurisdiction=snapshot.jurisdiction,
        snapshot_version=snapshot.snapshot_version,
        effective_from=snapshot.effective_from,
        effective_to=snapshot.effective_to,
        approval_status=PolicyApprovalStatus(state.approval_status),
        activation_status=PolicyActivationStatus(state.activation_status),
        version=state.version,
    )


# 1. 输入：调用方传入的 left、right。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ColumnElement[bool]；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _tenant_equal(
    left: InstrumentedAttribute[UUID | None], right: InstrumentedAttribute[UUID | None]
) -> ColumnElement[bool]:
    return left.is_not_distinct_from(right)


# 1. 输入：调用方传入的 column、tenant_id。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ColumnElement[bool]；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _tenant_matches(
    column: InstrumentedAttribute[UUID | None], tenant_id: UUID | None
) -> ColumnElement[bool]:
    return column.is_(None) if tenant_id is None else column == tenant_id
