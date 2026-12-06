"""Scoped PostgreSQL ports for attachment safety processing.

These adapters are intentionally the only attachment Worker code that opens database sessions.
They reload every scope reference from the claimed durable job and commit pages, chunks, index jobs
and Outbox events in one transaction.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.app.models.attachment import AttachmentProcessingJob, CaseAttachment
from apps.api.app.models.evidence import EvidenceSourceVersion
from apps.api.app.services.attachment_page_activation_service import (
    AttachmentPageActivationRequest,
    AttachmentPageActivationService,
)
from apps.api.app.services.source_index_planning_service import (
    SourceIndexPlanningRequest,
    SourceIndexPlanningService,
)
from apps.worker.worker.services.case_attachment_processor import AttachmentSource
from packages.file_safety.contracts import FileSignature, SanitizationResult
from packages.ingestion.parent_child_chunker import ChunkSet
from packages.ingestion.safe_document_parser import ParsedSafeDocument
from packages.schemas.attachment_types import ClaimedProcessingJob
from packages.schemas.search_index_types import SearchCollectionFamily


class AttachmentProcessingScopeUnavailable(RuntimeError):
    """A delivery refers to a stale, replaced or cross-scope attachment source."""


@dataclass(frozen=True, slots=True)
class AttachmentIndexConfiguration:
    physical_collection: str
    embedding_config_version: str
    retrieval_config_version: str
    chunk_config_version: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentIndexConfiguration 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if not all(
            value.strip()
            for value in (
                self.physical_collection,
                self.embedding_config_version,
                self.retrieval_config_version,
                self.chunk_config_version,
            )
        ):
            raise ValueError("attachment index configuration must be explicit")


class PostgresAttachmentSourcePort:
    # 1. 输入：调用方传入的 self、sessions。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresAttachmentSourcePort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PostgresAttachmentSourcePort 所属的业务约束。
    # 3. 输出：返回签名约定的 AttachmentSource；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def load_source(self, *, job: ClaimedProcessingJob) -> AttachmentSource:
        async with self._sessions() as session:
            row = await session.execute(
                select(AttachmentProcessingJob, CaseAttachment, EvidenceSourceVersion)
                .join(
                    CaseAttachment,
                    (CaseAttachment.tenant_id == AttachmentProcessingJob.tenant_id)
                    & (CaseAttachment.case_id == AttachmentProcessingJob.case_id)
                    & (CaseAttachment.attachment_id == AttachmentProcessingJob.attachment_id),
                )
                .join(
                    EvidenceSourceVersion,
                    (EvidenceSourceVersion.tenant_id == AttachmentProcessingJob.tenant_id)
                    & (EvidenceSourceVersion.source_id == CaseAttachment.source_id)
                    & (
                        EvidenceSourceVersion.source_version_id
                        == AttachmentProcessingJob.source_version_id
                    ),
                )
                .where(
                    AttachmentProcessingJob.processing_job_id == job.processing_job_id,
                    AttachmentProcessingJob.tenant_id == job.tenant_id,
                    AttachmentProcessingJob.case_id == job.case_id,
                    AttachmentProcessingJob.attachment_id == job.attachment_id,
                    AttachmentProcessingJob.source_version_id == job.source_version_id,
                    AttachmentProcessingJob.status == "processing",
                    AttachmentProcessingJob.lease_owner == job.lease_owner,
                    AttachmentProcessingJob.lease_token == job.lease_token,
                    AttachmentProcessingJob.version == job.version,
                    CaseAttachment.pending_source_version_id == job.source_version_id,
                    CaseAttachment.lifecycle_status == "active",
                )
            )
            result = row.one_or_none()
            if result is None:
                raise AttachmentProcessingScopeUnavailable("attachment_processing_scope_unavailable")
            _, _, source_version = result
            if not source_version.raw_storage_ref:
                raise AttachmentProcessingScopeUnavailable("attachment_raw_object_unavailable")
            return AttachmentSource(
                raw_storage_ref=source_version.raw_storage_ref,
                declared_mime_type=source_version.submitted_mime_type,
                original_checksum=source_version.original_checksum,
            )


class PostgresAttachmentAuthorityPort:
    # 1. 输入：调用方传入的 self、sessions、index_config、processing_config_version。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresAttachmentAuthorityPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        sessions: async_sessionmaker[AsyncSession],
        index_config: AttachmentIndexConfiguration,
        processing_config_version: str,
    ) -> None:
        if not processing_config_version.strip():
            raise ValueError("processing_config_version is required")
        self._sessions = sessions
        self._index_config = index_config
        self._processing_config_version = processing_config_version

    # 1. 输入：调用方传入的 self、job、document、chunks、sanitized、sanitized_storage_ref、signature、original_checksum。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresAttachmentAuthorityPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def persist_pages_and_plan_index(
        self,
        *,
        job: ClaimedProcessingJob,
        document: ParsedSafeDocument,
        chunks: ChunkSet,
        sanitized: SanitizationResult,
        sanitized_storage_ref: str,
        signature: FileSignature,
        original_checksum: str,
    ) -> None:
        if not sanitized_storage_ref.startswith("safe/"):
            raise ValueError("sanitized attachment must use an application safe-object reference")
        async with self._sessions() as session, session.begin():
            attachment = await session.scalar(
                select(CaseAttachment)
                .where(
                    CaseAttachment.tenant_id == job.tenant_id,
                    CaseAttachment.case_id == job.case_id,
                    CaseAttachment.attachment_id == job.attachment_id,
                    CaseAttachment.pending_source_version_id == job.source_version_id,
                    CaseAttachment.lifecycle_status == "active",
                )
                .with_for_update()
            )
            source_version = await session.scalar(
                select(EvidenceSourceVersion)
                .where(
                    EvidenceSourceVersion.tenant_id == job.tenant_id,
                    EvidenceSourceVersion.source_version_id == job.source_version_id,
                )
                .with_for_update()
            )
            if attachment is None or source_version is None or source_version.source_id != attachment.source_id:
                raise AttachmentProcessingScopeUnavailable("attachment_activation_scope_unavailable")
            if source_version.original_checksum not in {None, original_checksum}:
                raise AttachmentProcessingScopeUnavailable("attachment_original_checksum_changed")
            source_version.detected_mime_type = signature.detected_mime_type
            activated = await AttachmentPageActivationService(session).activate_in_transaction(
                request=AttachmentPageActivationRequest(
                    tenant_id=job.tenant_id,
                    case_id=job.case_id,
                    attachment_id=job.attachment_id,
                    source_version_id=job.source_version_id,
                    sanitized_storage_ref=sanitized_storage_ref,
                    sanitized_checksum=sanitized.output_sha256,
                    processing_config_version=self._processing_config_version,
                    parsed_document=document,
                )
            )
            if not activated.activated:
                raise AttachmentProcessingScopeUnavailable("attachment_case_page_limit_exceeded")
            await SourceIndexPlanningService(session).plan_in_transaction(
                request=SourceIndexPlanningRequest(
                    tenant_id=job.tenant_id,
                    case_id=job.case_id,
                    attachment_id=job.attachment_id,
                    source_id=source_version.source_id,
                    source_version_id=job.source_version_id,
                    chunks=chunks,
                    collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS,
                    physical_collection=self._index_config.physical_collection,
                    embedding_config_version=self._index_config.embedding_config_version,
                    retrieval_config_version=self._index_config.retrieval_config_version,
                    chunk_config_version=self._index_config.chunk_config_version,
                )
            )
