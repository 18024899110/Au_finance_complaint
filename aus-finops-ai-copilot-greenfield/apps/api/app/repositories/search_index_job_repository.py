"""CAS and lease operations for actual Milvus indexing work."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import exists, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.search_index import (
    SearchIndexJob,
    SearchIndexJobAttempt,
    SearchIndexVerification,
    SourceIndexManifest,
)
from apps.api.app.services.attachment_readiness_service import AttachmentReadinessService
from apps.api.app.services.experience_publication_service import ExperiencePublicationService
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.search_index_types import (
    ClaimedSearchIndexJob,
    JobClaimRejected,
    SearchCollectionFamily,
    SearchIndexClaimResult,
    SearchIndexJobStatus,
    SearchIndexOperation,
)


@dataclass(frozen=True, slots=True)
class ExpiredSearchIndexJobRef:
    job_id: UUID
    scope_kind: KnowledgeScopeKind
    tenant_id: UUID | None


class SearchIndexJobRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchIndexClaimResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def claim(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> SearchIndexClaimResult:
        result = await self._session.execute(
            update(SearchIndexJob)
            .where(
                SearchIndexJob.job_id == job_id,
                SearchIndexJob.status.in_(
                    (SearchIndexJobStatus.PENDING.value, SearchIndexJobStatus.RETRY_PENDING.value)
                ),
                SearchIndexJob.available_at <= now,
            )
            .values(
                status=SearchIndexJobStatus.PROCESSING.value,
                lease_owner=worker_id,
                lease_token=lease_token,
                lease_expires_at=lease_until,
                heartbeat_at=now,
                attempts=SearchIndexJob.attempts + 1,
                version=SearchIndexJob.version + 1,
            )
            .returning(SearchIndexJob)
        )
        job = result.scalar_one_or_none()
        if job is not None:
            self._session.add(
                SearchIndexJobAttempt(
                    job_id=job.job_id,
                    attempt_number=job.attempts,
                    worker_id=worker_id,
                    outcome="claimed",
                )
            )
            await self._session.flush()
            return _claimed(job)
        status = await self._session.scalar(
            select(SearchIndexJob.status).where(SearchIndexJob.job_id == job_id)
        )
        if status is None:
            return JobClaimRejected(job_id=job_id, reason="not_found")
        if status == SearchIndexJobStatus.COMPLETED.value:
            return JobClaimRejected(job_id=job_id, reason="already_completed")
        if status == SearchIndexJobStatus.PROCESSING.value:
            return JobClaimRejected(job_id=job_id, reason="lease_held")
        return JobClaimRejected(job_id=job_id, reason="not_dispatchable")

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、now、lease_until。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedSearchIndexJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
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
        result = await self._session.execute(
            update(SearchIndexJob)
            .where(
                SearchIndexJob.job_id == job_id,
                SearchIndexJob.status == SearchIndexJobStatus.PROCESSING.value,
                SearchIndexJob.lease_owner == lease_owner,
                SearchIndexJob.lease_token == lease_token,
                SearchIndexJob.version == expected_version,
                SearchIndexJob.lease_expires_at > now,
            )
            .values(
                heartbeat_at=now,
                lease_expires_at=lease_until,
                version=SearchIndexJob.version + 1,
            )
            .returning(SearchIndexJob)
        )
        job = result.scalar_one_or_none()
        return _claimed(job) if job is not None else None

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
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
        return await self._finish(
            job_id=job_id,
            lease_owner=lease_owner,
            lease_token=lease_token,
            expected_version=expected_version,
            error_code=error_code,
            status=SearchIndexJobStatus.RETRY_PENDING,
            now=now,
        )

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def fail(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool:
        return await self._finish(
            job_id=job_id,
            lease_owner=lease_owner,
            lease_token=lease_token,
            expected_version=expected_version,
            error_code=error_code,
            status=SearchIndexJobStatus.FAILED,
            now=now,
        )

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、verification_ref、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchIndexJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def complete_after_verification(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        verification_ref: UUID,
        now: datetime,
    ) -> SearchIndexJob | None:
        manifest_proves_completion = exists(
            select(SourceIndexManifest.manifest_id).where(
                SourceIndexManifest.manifest_id == verification_ref,
                SourceIndexManifest.scope_kind == SearchIndexJob.scope_kind,
                SourceIndexManifest.tenant_id.is_not_distinct_from(SearchIndexJob.tenant_id),
                SourceIndexManifest.source_id == SearchIndexJob.source_id,
                SourceIndexManifest.source_version_id == SearchIndexJob.source_version_id,
                SourceIndexManifest.physical_collection == SearchIndexJob.physical_collection,
                SourceIndexManifest.embedding_config_version == SearchIndexJob.embedding_config_version,
                SourceIndexManifest.retrieval_config_version == SearchIndexJob.retrieval_config_version,
                SourceIndexManifest.reconciliation_status == "complete",
                SourceIndexManifest.proof_at.is_not(None),
                SourceIndexManifest.searchable_verified_count
                == SourceIndexManifest.expected_child_count,
            )
        )
        result = await self._session.execute(
            update(SearchIndexJob)
            .where(
                SearchIndexJob.job_id == job_id,
                SearchIndexJob.status == SearchIndexJobStatus.PROCESSING.value,
                SearchIndexJob.lease_owner == lease_owner,
                SearchIndexJob.lease_token == lease_token,
                SearchIndexJob.version == expected_version,
                manifest_proves_completion,
            )
            .values(
                status=SearchIndexJobStatus.COMPLETED.value,
                completed_at=now,
                lease_owner=None,
                lease_token=None,
                lease_expires_at=None,
                heartbeat_at=None,
                version=SearchIndexJob.version + 1,
            )
            .returning(SearchIndexJob)
        )
        completed = result.scalar_one_or_none()
        if (
            completed is not None
            and completed.scope_kind == KnowledgeScopeKind.TENANT.value
            and completed.tenant_id is not None
            and completed.collection_family == SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value
        ):
            await AttachmentReadinessService(self._session).promote(
                tenant_id=completed.tenant_id,
                source_id=completed.source_id,
                source_version_id=completed.source_version_id,
            )
        if (
            completed is not None
            and completed.scope_kind == KnowledgeScopeKind.TENANT.value
            and completed.tenant_id is not None
            and completed.collection_family == SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value
        ):
            await ExperiencePublicationService(self._session).activate_after_index_reconciliation(
                tenant_id=completed.tenant_id,
                version_id=completed.source_version_id,
                reconciliation_id=verification_ref,
                operation_id=uuid4(),
                now=now,
            )
        return completed

    # 1. 输入：调用方传入的 self、completed。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _enqueue_reconciliation_if_ready(self, *, completed: SearchIndexJob) -> None:
        manifest = await self._session.scalar(
            select(SourceIndexManifest)
            .where(
                SourceIndexManifest.scope_kind == completed.scope_kind,
                SourceIndexManifest.tenant_id.is_not_distinct_from(completed.tenant_id),
                SourceIndexManifest.source_id == completed.source_id,
                SourceIndexManifest.source_version_id == completed.source_version_id,
                SourceIndexManifest.physical_collection == completed.physical_collection,
                SourceIndexManifest.embedding_config_version == completed.embedding_config_version,
                SourceIndexManifest.retrieval_config_version == completed.retrieval_config_version,
                SourceIndexManifest.is_active.is_(True),
            )
            .with_for_update()
        )
        if manifest is None:
            return
        incomplete_child = await self._session.scalar(
            select(SearchIndexJob.job_id)
            .where(
                SearchIndexJob.scope_kind == completed.scope_kind,
                SearchIndexJob.tenant_id.is_not_distinct_from(completed.tenant_id),
                SearchIndexJob.source_version_id == completed.source_version_id,
                SearchIndexJob.physical_collection == completed.physical_collection,
                SearchIndexJob.embedding_config_version == completed.embedding_config_version,
                SearchIndexJob.retrieval_config_version == completed.retrieval_config_version,
                SearchIndexJob.operation == SearchIndexOperation.UPSERT_CHUNK.value,
                SearchIndexJob.status != SearchIndexJobStatus.COMPLETED.value,
            )
            .limit(1)
        )
        if incomplete_child is not None:
            return
        reconcile = await self._session.scalar(
            select(SearchIndexJob).where(
                SearchIndexJob.scope_kind == completed.scope_kind,
                SearchIndexJob.tenant_id.is_not_distinct_from(completed.tenant_id),
                SearchIndexJob.source_id == completed.source_id,
                SearchIndexJob.source_version_id == completed.source_version_id,
                SearchIndexJob.physical_collection == completed.physical_collection,
                SearchIndexJob.embedding_config_version == completed.embedding_config_version,
                SearchIndexJob.retrieval_config_version == completed.retrieval_config_version,
                SearchIndexJob.operation == SearchIndexOperation.RECONCILE_SOURCE.value,
                SearchIndexJob.status.in_(
                    (SearchIndexJobStatus.PENDING.value, SearchIndexJobStatus.RETRY_PENDING.value)
                ),
            )
            .with_for_update()
        )
        if reconcile is None:
            return
        key = f"search.index.requested:{reconcile.job_id}"
        existing_event = await self._session.scalar(
            select(OutboxEvent.outbox_event_id).where(OutboxEvent.idempotency_key == key)
        )
        if existing_event is None:
            self._session.add(
                OutboxEvent(
                    scope_kind=reconcile.scope_kind,
                    tenant_id=reconcile.tenant_id,
                    event_type="search.index.requested",
                    reference_type="search_index_job",
                    reference_id=reconcile.job_id,
                    routing_key="milvus_index",
                    idempotency_key=key,
                )
            )

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、verification_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchIndexJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def complete_chunk_after_strong_readback(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        verification_id: UUID,
        now: datetime,
    ) -> SearchIndexJob | None:
        verified = exists(
            select(SearchIndexVerification.verification_id).where(
                SearchIndexVerification.verification_id == verification_id,
                SearchIndexVerification.job_id == SearchIndexJob.job_id,
                SearchIndexVerification.scope_kind == SearchIndexJob.scope_kind,
                SearchIndexVerification.tenant_id.is_not_distinct_from(SearchIndexJob.tenant_id),
                SearchIndexVerification.physical_collection == SearchIndexJob.physical_collection,
                SearchIndexVerification.expected_content_hash == SearchIndexJob.expected_content_hash,
                SearchIndexVerification.consistency_level == "strong",
                SearchIndexVerification.status == "verified",
            )
        )
        result = await self._session.execute(
            update(SearchIndexJob)
            .where(
                SearchIndexJob.job_id == job_id,
                SearchIndexJob.operation == SearchIndexOperation.UPSERT_CHUNK.value,
                SearchIndexJob.status == SearchIndexJobStatus.PROCESSING.value,
                SearchIndexJob.lease_owner == lease_owner,
                SearchIndexJob.lease_token == lease_token,
                SearchIndexJob.version == expected_version,
                verified,
            )
            .values(
                status=SearchIndexJobStatus.COMPLETED.value,
                completed_at=now,
                lease_owner=None,
                lease_token=None,
                lease_expires_at=None,
                heartbeat_at=None,
                version=SearchIndexJob.version + 1,
            )
            .returning(SearchIndexJob)
        )
        completed = result.scalar_one_or_none()
        if completed is not None:
            await self._enqueue_reconciliation_if_ready(completed=completed)
        return completed

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、verification_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchIndexJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def complete_delete_after_strong_readback(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        verification_id: UUID,
        now: datetime,
    ) -> SearchIndexJob | None:
        verified = exists(
            select(SearchIndexVerification.verification_id).where(
                SearchIndexVerification.verification_id == verification_id,
                SearchIndexVerification.job_id == SearchIndexJob.job_id,
                SearchIndexVerification.scope_kind == SearchIndexJob.scope_kind,
                SearchIndexVerification.tenant_id.is_not_distinct_from(SearchIndexJob.tenant_id),
                SearchIndexVerification.physical_collection == SearchIndexJob.physical_collection,
                SearchIndexVerification.expected_content_hash == SearchIndexJob.expected_content_hash,
                SearchIndexVerification.consistency_level == "strong",
                SearchIndexVerification.status == "verified",
            )
        )
        result = await self._session.execute(
            update(SearchIndexJob)
            .where(
                SearchIndexJob.job_id == job_id,
                SearchIndexJob.operation == SearchIndexOperation.DELETE_CHUNK.value,
                SearchIndexJob.status == SearchIndexJobStatus.PROCESSING.value,
                SearchIndexJob.lease_owner == lease_owner,
                SearchIndexJob.lease_token == lease_token,
                SearchIndexJob.version == expected_version,
                verified,
            )
            .values(
                status=SearchIndexJobStatus.COMPLETED.value,
                completed_at=now,
                lease_owner=None,
                lease_token=None,
                lease_expires_at=None,
                heartbeat_at=None,
                version=SearchIndexJob.version + 1,
            )
            .returning(SearchIndexJob)
        )
        return result.scalar_one_or_none()

    # 1. 输入：调用方传入的 self、now、limit。
    # 2. 逻辑：按范围列出目标记录，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ExpiredSearchIndexJobRef, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_expired_for_watchdog(
        self, *, now: datetime, limit: int
    ) -> tuple[ExpiredSearchIndexJobRef, ...]:
        rows = await self._session.execute(
            select(SearchIndexJob.job_id, SearchIndexJob.scope_kind, SearchIndexJob.tenant_id)
            .where(
                SearchIndexJob.status == SearchIndexJobStatus.PROCESSING.value,
                SearchIndexJob.lease_expires_at <= now,
            )
            .order_by(SearchIndexJob.lease_expires_at, SearchIndexJob.job_id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return tuple(
            ExpiredSearchIndexJobRef(
                job_id=job_id,
                scope_kind=KnowledgeScopeKind(scope_kind),
                tenant_id=tenant_id,
            )
            for job_id, scope_kind, tenant_id in rows.tuples()
        )

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、error_code、status、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchIndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _finish(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        error_code: str,
        status: SearchIndexJobStatus,
        now: datetime,
    ) -> bool:
        result = cast(
            CursorResult[Any],
            await self._session.execute(
                update(SearchIndexJob)
                .where(
                    SearchIndexJob.job_id == job_id,
                    SearchIndexJob.status == SearchIndexJobStatus.PROCESSING.value,
                    SearchIndexJob.lease_owner == lease_owner,
                    SearchIndexJob.lease_token == lease_token,
                    SearchIndexJob.version == expected_version,
                    SearchIndexJob.lease_expires_at > now,
                )
                .values(
                    status=status.value,
                    error_code=error_code,
                    lease_owner=None,
                    lease_token=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                    version=SearchIndexJob.version + 1,
                )
            ),
        )
        return bool(result.rowcount)


# 1. 输入：调用方传入的 job。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ClaimedSearchIndexJob；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _claimed(job: SearchIndexJob) -> ClaimedSearchIndexJob:
    if job.lease_owner is None or job.lease_token is None or job.lease_expires_at is None:
        raise RuntimeError("Claimed search index job is missing lease data")
    return ClaimedSearchIndexJob(
        job_id=job.job_id,
        scope_kind=KnowledgeScopeKind(job.scope_kind),
        tenant_id=job.tenant_id,
        operation=SearchIndexOperation(job.operation),
        collection_family=SearchCollectionFamily(job.collection_family),
        physical_collection=job.physical_collection,
        source_id=job.source_id,
        source_version_id=job.source_version_id,
        chunk_id=job.chunk_id,
        expected_content_hash=job.expected_content_hash,
        embedding_config_version=job.embedding_config_version,
        retrieval_config_version=job.retrieval_config_version,
        lease_owner=job.lease_owner,
        lease_token=job.lease_token,
        lease_expires_at=job.lease_expires_at,
        version=job.version,
    )
