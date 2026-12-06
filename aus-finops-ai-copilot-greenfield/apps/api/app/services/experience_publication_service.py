"""Atomically approve and stage a sanitized experience for the Milvus Worker."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.historical_experience.chunking import (
    ExperienceChunkDraft,
    ExperienceChunkProfile,
    build_experience_chunks,
)
from apps.api.app.domain.search_index.idempotency import (
    build_experience_milvus_entity_id,
    build_experience_search_index_idempotency_key,
)
from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.experience_privacy import ExperiencePrivacyAssessment
from apps.api.app.models.historical_experience import (
    ExperienceApproval,
    ExperienceChunk,
    ExperienceIndexItem,
    ExperienceLifecycleEvent,
    ExperienceVersion,
    ExperienceVersionLifecycleState,
    HistoricalCaseExperience,
)
from apps.api.app.models.search_collection import (
    SearchCollectionFamilyState,
    SearchCollectionVersion,
)
from apps.api.app.models.search_index import SearchIndexJob, SourceIndexManifest
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.historical_case_experience_service import HistoricalCaseExperienceService
from packages.schemas.experience import (
    ExperienceApprovalStage,
    ExperienceLifecycleStatus,
    ExperiencePublicationRef,
)
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.search_index_types import SearchCollectionFamily, SearchIndexOperation


class ExperiencePublicationConflict(RuntimeError):
    """The exact sanitized version cannot be staged for publication."""


class ExperiencePublicationService:
    # 1. 输入：调用方传入的 self、session、chunk_profile。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperiencePublicationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession, *, chunk_profile: ExperienceChunkProfile | None = None) -> None:
        self._session = session
        self._chunk_profile = chunk_profile
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、version_id、expected_content_hash、privacy_approval_id、reason_code、operation_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperiencePublicationService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperiencePublicationRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def approve_knowledge_and_schedule_index(
        self,
        *,
        actor: AuthorizedActor,
        version_id: UUID,
        expected_content_hash: str,
        privacy_approval_id: UUID,
        reason_code: str,
        operation_id: UUID,
        now: datetime | None = None,
    ) -> ExperiencePublicationRef:
        HistoricalCaseExperienceService.authorize_knowledge_publication(actor)
        if not reason_code.strip():
            raise ExperiencePublicationConflict("publication_reason_required")
        if self._chunk_profile is None:
            raise ExperiencePublicationConflict("experience_chunk_profile_not_configured")
        now = now or datetime.now().astimezone()
        async with self._transaction():
            version, state, experience = await self._lock_target(actor.tenant_id, version_id)
            if version.content_hash != expected_content_hash:
                raise ExperiencePublicationConflict("experience_content_hash_mismatch")
            if state.lifecycle_status != ExperienceLifecycleStatus.KNOWLEDGE_REVIEW_PENDING.value:
                raise ExperiencePublicationConflict("experience_version_not_pending_knowledge_review")
            assessment = await self._publishable_assessment(
                tenant_id=actor.tenant_id,
                version_id=version_id,
                assessment_id=state.privacy_assessment_id,
            )
            privacy_approval = await self._privacy_approval(
                tenant_id=actor.tenant_id,
                version_id=version_id,
                approval_id=privacy_approval_id,
                content_hash=expected_content_hash,
            )
            existing = await self._session.scalar(
                select(ExperienceApproval).where(
                    ExperienceApproval.tenant_id == actor.tenant_id,
                    ExperienceApproval.version_id == version_id,
                    ExperienceApproval.stage == ExperienceApprovalStage.KNOWLEDGE.value,
                )
            )
            if existing is not None:
                raise ExperiencePublicationConflict("experience_stage_already_decided")
            collection = await self._active_collection()
            chunks = build_experience_chunks(
                version_id=version_id,
                canonical_search_text=version.canonical_search_text,
                profile=self._chunk_profile,
            )
            approval = ExperienceApproval(
                tenant_id=actor.tenant_id,
                version_id=version_id,
                stage=ExperienceApprovalStage.KNOWLEDGE.value,
                content_hash=expected_content_hash,
                actor_id=_human_user_id(actor),
                actor_role="knowledge_manager",
                decision="approve",
                reason=reason_code,
            )
            self._session.add(approval)
            self._session.add_all(
                _chunk_model(
                    tenant_id=actor.tenant_id,
                    version_id=version_id,
                    chunk=draft,
                )
                for draft in (chunks.parent, *chunks.children)
            )
            await self._session.flush()
            manifest = SourceIndexManifest(
                scope_kind=KnowledgeScopeKind.TENANT.value,
                tenant_id=actor.tenant_id,
                source_id=experience.experience_id,
                source_version_id=version_id,
                expected_child_count=len(chunks.children),
                aggregate_identity_hash=expected_content_hash,
                aggregate_content_hash=expected_content_hash,
                collection_family=SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value,
                physical_collection=collection.physical_collection,
                embedding_config_version=collection.embedding_config_version,
                retrieval_config_version=collection.retrieval_config_version,
            )
            self._session.add(manifest)
            await self._session.flush()
            jobs = [
                _index_job(
                    tenant_id=actor.tenant_id,
                    experience_id=experience.experience_id,
                    version_id=version_id,
                    chunk=draft,
                    physical_collection=collection.physical_collection,
                    embedding_config_version=collection.embedding_config_version,
                    retrieval_config_version=collection.retrieval_config_version,
                )
                for draft in chunks.children
            ]
            jobs.append(
                _reconciliation_job(
                    tenant_id=actor.tenant_id,
                    experience_id=experience.experience_id,
                    version_id=version_id,
                    physical_collection=collection.physical_collection,
                    embedding_config_version=collection.embedding_config_version,
                    retrieval_config_version=collection.retrieval_config_version,
                )
            )
            self._session.add_all(jobs)
            await self._session.flush()
            outbox_events = [
                OutboxEvent(
                    scope_kind=KnowledgeScopeKind.TENANT.value,
                    tenant_id=actor.tenant_id,
                    event_type="search.index.requested",
                    reference_type="search_index_job",
                    reference_id=job.job_id,
                    routing_key="milvus_index",
                    idempotency_key=f"search.index.requested:{job.job_id}",
                )
                for job in jobs
                if job.operation == SearchIndexOperation.UPSERT_CHUNK.value
            ]
            self._session.add_all(outbox_events)
            old_status = state.lifecycle_status
            state.lifecycle_status = ExperienceLifecycleStatus.INDEXING_PENDING.value
            state.knowledge_approval_id = approval.approval_id
            state.state_version += 1
            experience.pending_version_id = version_id
            experience.lifecycle_status = ExperienceLifecycleStatus.INDEXING_PENDING.value
            experience.version += 1
            self._session.add(
                ExperienceLifecycleEvent(
                    tenant_id=actor.tenant_id,
                    experience_id=experience.experience_id,
                    version_id=version_id,
                    from_status=old_status,
                    to_status=ExperienceLifecycleStatus.INDEXING_PENDING.value,
                    reason_code=reason_code,
                    actor_id=_human_user_id(actor),
                    operation_id=operation_id,
                    event_metadata={
                        "knowledge_approval_id": str(approval.approval_id),
                        "privacy_approval_id": str(privacy_approval.approval_id),
                        "privacy_assessment_id": str(assessment.assessment_id),
                        "manifest_id": str(manifest.manifest_id),
                    },
                )
            )
            await self._audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor,
                    action="experience.publication.indexing_scheduled",
                    object_type="experience_version",
                    object_id=str(version_id),
                    data_classification="operational",
                    before_summary={"status": old_status},
                    after_summary={"status": ExperienceLifecycleStatus.INDEXING_PENDING.value},
                    metadata={"operation_id": str(operation_id), "manifest_id": str(manifest.manifest_id)},
                )
            )
            return ExperiencePublicationRef(
                version_id=version_id,
                knowledge_approval_id=approval.approval_id,
                chunk_ids=tuple(draft.chunk_id for draft in (chunks.parent, *chunks.children)),
                index_job_ids=tuple(job.job_id for job in jobs),
                outbox_event_ids=tuple(event.outbox_event_id for event in outbox_events),
                lifecycle_status=ExperienceLifecycleStatus.INDEXING_PENDING,
            )

    # 1. 输入：调用方传入的 self、tenant_id、version_id、reconciliation_id、operation_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperiencePublicationService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceLifecycleStatus；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def activate_after_index_reconciliation(
        self,
        *,
        tenant_id: UUID,
        version_id: UUID,
        reconciliation_id: UUID,
        operation_id: UUID,
        now: datetime | None = None,
    ) -> ExperienceLifecycleStatus:
        now = now or datetime.now().astimezone()
        async with self._transaction():
            version = await self._session.scalar(
                select(ExperienceVersion)
                .where(ExperienceVersion.tenant_id == tenant_id, ExperienceVersion.version_id == version_id)
                .with_for_update()
            )
            state = await self._session.scalar(
                select(ExperienceVersionLifecycleState)
                .where(ExperienceVersionLifecycleState.tenant_id == tenant_id, ExperienceVersionLifecycleState.version_id == version_id)
                .with_for_update()
            )
            if version is None or state is None:
                raise ExperiencePublicationConflict("experience_version_not_found")
            experience = await self._session.scalar(
                select(HistoricalCaseExperience)
                .where(
                    HistoricalCaseExperience.tenant_id == tenant_id,
                    HistoricalCaseExperience.experience_id == version.experience_id,
                )
                .with_for_update()
            )
            if state.lifecycle_status == ExperienceLifecycleStatus.PUBLISHED.value:
                return ExperienceLifecycleStatus.PUBLISHED
            if state.lifecycle_status != ExperienceLifecycleStatus.INDEXING_PENDING.value:
                raise ExperiencePublicationConflict("experience_version_not_pending_index")
            manifest = await self._session.scalar(
                select(SourceIndexManifest).where(
                    SourceIndexManifest.manifest_id == reconciliation_id,
                    SourceIndexManifest.tenant_id == tenant_id,
                    SourceIndexManifest.source_id == version.experience_id,
                    SourceIndexManifest.source_version_id == version_id,
                    SourceIndexManifest.collection_family
                    == SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value,
                    SourceIndexManifest.reconciliation_status == "complete",
                )
            )
            if manifest is None:
                raise ExperiencePublicationConflict("experience_reconciliation_not_complete")
            jobs = tuple(
                await self._session.scalars(
                    select(SearchIndexJob).where(
                        SearchIndexJob.tenant_id == tenant_id,
                        SearchIndexJob.source_id == version.experience_id,
                        SearchIndexJob.source_version_id == version_id,
                        SearchIndexJob.collection_family == SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value,
                        SearchIndexJob.operation == SearchIndexOperation.UPSERT_CHUNK.value,
                    )
                )
            )
            if not jobs or any(job.status != "completed" for job in jobs):
                raise ExperiencePublicationConflict("experience_index_jobs_incomplete")
            existing_items = tuple(
                await self._session.scalars(
                    select(ExperienceIndexItem).where(
                        ExperienceIndexItem.tenant_id == tenant_id,
                        ExperienceIndexItem.version_id == version_id,
                    )
                )
            )
            if existing_items:
                raise ExperiencePublicationConflict("experience_index_items_already_recorded")
            for job in jobs:
                chunk = await self._session.get(ExperienceChunk, job.chunk_id)
                if chunk is None or chunk.chunk_kind != "child":
                    raise ExperiencePublicationConflict("experience_child_chunk_missing")
                entity_id = build_experience_milvus_entity_id(
                    experience_id=version.experience_id,
                    version_id=version_id,
                    chunk_id=chunk.chunk_id,
                    processing_config_version=self._processing_config(job),
                )
                self._session.add(
                    ExperienceIndexItem(
                        tenant_id=tenant_id,
                        version_id=version_id,
                        chunk_id=chunk.chunk_id,
                        entity_id=entity_id,
                        collection_family=job.collection_family,
                        physical_collection=job.physical_collection,
                        processing_config_version=self._processing_config(job),
                        search_index_job_id=job.job_id,
                        reconciliation_id=reconciliation_id,
                        content_hash=chunk.content_hash,
                    )
                )
            old_status = state.lifecycle_status
            state.lifecycle_status = ExperienceLifecycleStatus.PUBLISHED.value
            state.state_version += 1
            if experience is not None:
                experience.current_version_id = version_id
                experience.pending_version_id = None
                experience.lifecycle_status = ExperienceLifecycleStatus.PUBLISHED.value
                experience.version += 1
            self._session.add(
                ExperienceLifecycleEvent(
                    tenant_id=tenant_id,
                    experience_id=version.experience_id,
                    version_id=version_id,
                    from_status=old_status,
                    to_status=ExperienceLifecycleStatus.PUBLISHED.value,
                    reason_code="index_reconciled",
                    actor_id=None,
                    operation_id=operation_id,
                    event_metadata={"reconciliation_id": str(reconciliation_id), "activated_at": now.isoformat()},
                )
            )
            return ExperienceLifecycleStatus.PUBLISHED

    # 1. 输入：调用方传入的 self、tenant_id、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperiencePublicationService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ExperienceVersion, ExperienceVersionLifecycleState, HistoricalCaseExperience]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lock_target(
        self, tenant_id: UUID, version_id: UUID
    ) -> tuple[ExperienceVersion, ExperienceVersionLifecycleState, HistoricalCaseExperience]:
        version = await self._session.scalar(
            select(ExperienceVersion)
            .where(ExperienceVersion.tenant_id == tenant_id, ExperienceVersion.version_id == version_id)
            .with_for_update()
        )
        state = await self._session.scalar(
            select(ExperienceVersionLifecycleState)
            .where(ExperienceVersionLifecycleState.tenant_id == tenant_id, ExperienceVersionLifecycleState.version_id == version_id)
            .with_for_update()
        )
        if version is None or state is None:
            raise ExperiencePublicationConflict("experience_version_not_found")
        experience = await self._session.scalar(
            select(HistoricalCaseExperience)
            .where(
                HistoricalCaseExperience.tenant_id == tenant_id,
                HistoricalCaseExperience.experience_id == version.experience_id,
            )
            .with_for_update()
        )
        if experience is None:
            raise ExperiencePublicationConflict("experience_not_found")
        return version, state, experience

    # 1. 输入：调用方传入的 self、tenant_id、version_id、assessment_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperiencePublicationService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperiencePrivacyAssessment；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _publishable_assessment(
        self, *, tenant_id: UUID, version_id: UUID, assessment_id: UUID | None
    ) -> ExperiencePrivacyAssessment:
        if assessment_id is None:
            raise ExperiencePublicationConflict("publishable_privacy_assessment_required")
        assessment = await self._session.scalar(
            select(ExperiencePrivacyAssessment).where(
                ExperiencePrivacyAssessment.assessment_id == assessment_id,
                ExperiencePrivacyAssessment.tenant_id == tenant_id,
                ExperiencePrivacyAssessment.version_id == version_id,
                ExperiencePrivacyAssessment.publishable.is_(True),
            )
        )
        if assessment is None:
            raise ExperiencePublicationConflict("publishable_privacy_assessment_required")
        return assessment

    # 1. 输入：调用方传入的 self、tenant_id、version_id、approval_id、content_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperiencePublicationService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceApproval；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _privacy_approval(
        self, *, tenant_id: UUID, version_id: UUID, approval_id: UUID, content_hash: str
    ) -> ExperienceApproval:
        approval = await self._session.scalar(
            select(ExperienceApproval).where(
                ExperienceApproval.approval_id == approval_id,
                ExperienceApproval.tenant_id == tenant_id,
                ExperienceApproval.version_id == version_id,
                ExperienceApproval.stage == ExperienceApprovalStage.PRIVACY.value,
                ExperienceApproval.decision == "approve",
                ExperienceApproval.content_hash == content_hash,
            )
        )
        if approval is None:
            raise ExperiencePublicationConflict("privacy_approval_required")
        return approval

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperiencePublicationService 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchCollectionVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _active_collection(self) -> SearchCollectionVersion:
        family = await self._session.scalar(
            select(SearchCollectionFamilyState)
            .where(SearchCollectionFamilyState.family == SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value)
            .with_for_update()
        )
        if family is None or family.current_collection_version_id is None:
            raise ExperiencePublicationConflict("experience_collection_not_active")
        collection = await self._session.scalar(
            select(SearchCollectionVersion).where(
                SearchCollectionVersion.collection_version_id == family.current_collection_version_id,
                SearchCollectionVersion.family == SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value,
                SearchCollectionVersion.build_status == "ready",
                SearchCollectionVersion.reconciliation_status == "complete",
                SearchCollectionVersion.health_status == "healthy",
            )
        )
        if collection is None:
            raise ExperiencePublicationConflict("experience_collection_not_ready")
        return collection

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperiencePublicationService 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[None]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[None]:
        if self._session.in_transaction():
            yield
            return
        async with self._session.begin():
            yield

    # 1. 输入：调用方传入的 job。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperiencePublicationService 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _processing_config(job: SearchIndexJob) -> str:
        return f"{job.embedding_config_version}:{job.retrieval_config_version}"


# 1. 输入：调用方传入的 tenant_id、version_id、chunk。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceChunk；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _chunk_model(
    *, tenant_id: UUID, version_id: UUID, chunk: ExperienceChunkDraft
) -> ExperienceChunk:
    return ExperienceChunk(
        chunk_id=chunk.chunk_id,
        tenant_id=tenant_id,
        version_id=version_id,
        parent_chunk_id=chunk.parent_chunk_id,
        chunk_kind=chunk.chunk_kind,
        ordinal=chunk.ordinal,
        sanitized_text=chunk.sanitized_text,
        content_hash=chunk.content_hash,
        chunk_config_version=chunk.chunk_config_version,
        index_visibility="staged",
    )


# 1. 输入：调用方传入的 tenant_id、experience_id、version_id、chunk、physical_collection、embedding_config_version、retrieval_config_version。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 SearchIndexJob；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _index_job(
    *, tenant_id: UUID, experience_id: UUID, version_id: UUID, chunk: ExperienceChunkDraft, physical_collection: str,
    embedding_config_version: str, retrieval_config_version: str,
) -> SearchIndexJob:
    return SearchIndexJob(
        scope_kind=KnowledgeScopeKind.TENANT.value,
        tenant_id=tenant_id,
        operation=SearchIndexOperation.UPSERT_CHUNK.value,
        collection_family=SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value,
        physical_collection=physical_collection,
        source_id=experience_id,
        source_version_id=version_id,
        chunk_id=chunk.chunk_id,
        expected_content_hash=chunk.content_hash,
        embedding_config_version=embedding_config_version,
        retrieval_config_version=retrieval_config_version,
        idempotency_key=build_experience_search_index_idempotency_key(
            experience_id=experience_id,
            version_id=version_id,
            operation=SearchIndexOperation.UPSERT_CHUNK,
            chunk_id=chunk.chunk_id,
            physical_collection=physical_collection,
            processing_config_version=f"{embedding_config_version}:{retrieval_config_version}",
        ),
    )


# 1. 输入：调用方传入的 tenant_id、experience_id、version_id、physical_collection、embedding_config_version、retrieval_config_version。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 SearchIndexJob；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _reconciliation_job(
    *, tenant_id: UUID, experience_id: UUID, version_id: UUID, physical_collection: str,
    embedding_config_version: str, retrieval_config_version: str,
) -> SearchIndexJob:
    return SearchIndexJob(
        scope_kind=KnowledgeScopeKind.TENANT.value,
        tenant_id=tenant_id,
        operation=SearchIndexOperation.RECONCILE_SOURCE.value,
        collection_family=SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value,
        physical_collection=physical_collection,
        source_id=experience_id,
        source_version_id=version_id,
        chunk_id=None,
        expected_content_hash="0" * 64,
        embedding_config_version=embedding_config_version,
        retrieval_config_version=retrieval_config_version,
        idempotency_key=build_experience_search_index_idempotency_key(
            experience_id=experience_id,
            version_id=version_id,
            operation=SearchIndexOperation.RECONCILE_SOURCE,
            chunk_id=None,
            physical_collection=physical_collection,
            processing_config_version=f"{embedding_config_version}:{retrieval_config_version}",
        ),
    )


# 1. 输入：调用方传入的 actor。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _human_user_id(actor: AuthorizedActor) -> UUID:
    if actor.user_id is None:
        raise ExperiencePublicationConflict("human_reviewer_required")
    return actor.user_id
