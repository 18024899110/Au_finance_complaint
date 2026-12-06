"""Append-only reprocessing of explicitly retryable attachment sources."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.attachment import AttachmentProcessingJob, CaseAttachment
from apps.api.app.models.conversation import Conversation, OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from packages.schemas.attachment_types import ProcessingStage

RETRYABLE_FAILURE_CODES = frozenset({"sanitizer_unavailable", "ocr_unavailable", "index_failed"})


class AttachmentReprocessingConflict(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class AttachmentReprocessingResult:
    source_version_id: UUID
    processing_job_id: UUID


class AttachmentReprocessingService:
    """Creates a new source version and scanner job without mutating old source versions."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentReprocessingService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、case_id、attachment_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentReprocessingService 所属的业务约束。
    # 3. 输出：返回签名约定的 AttachmentReprocessingResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def reprocess(
        self, *, tenant_id: UUID, case_id: UUID, attachment_id: UUID
    ) -> AttachmentReprocessingResult:
        async with self._session.begin():
            attachment = await self._session.scalar(
                select(CaseAttachment)
                .where(
                    CaseAttachment.tenant_id == tenant_id,
                    CaseAttachment.case_id == case_id,
                    CaseAttachment.attachment_id == attachment_id,
                    CaseAttachment.lifecycle_status == "active",
                )
                .with_for_update()
            )
            if attachment is None:
                raise AttachmentReprocessingConflict("attachment_not_found")
            if not self._is_reprocessable(attachment):
                raise AttachmentReprocessingConflict("attachment_not_reprocessable")
            active_turn = await self._session.scalar(
                select(Conversation.conversation_id).where(
                    Conversation.tenant_id == tenant_id,
                    Conversation.case_id == case_id,
                    Conversation.active_turn_id.is_not(None),
                )
            )
            if active_turn is not None:
                raise AttachmentReprocessingConflict("active_turn_blocks_reprocessing")
            source = await self._session.scalar(
                select(EvidenceSource)
                .where(
                    EvidenceSource.tenant_id == tenant_id,
                    EvidenceSource.case_id == case_id,
                    EvidenceSource.source_id == attachment.source_id,
                    EvidenceSource.lifecycle_status == "active",
                )
                .with_for_update()
            )
            if source is None:
                raise AttachmentReprocessingConflict("attachment_source_unavailable")
            previous_version_id = attachment.pending_source_version_id or attachment.current_source_version_id
            if previous_version_id is None:
                raise AttachmentReprocessingConflict("attachment_source_version_unavailable")
            previous = await self._session.scalar(
                select(EvidenceSourceVersion)
                .where(
                    EvidenceSourceVersion.tenant_id == tenant_id,
                    EvidenceSourceVersion.source_id == source.source_id,
                    EvidenceSourceVersion.source_version_id == previous_version_id,
                )
                .with_for_update()
            )
            if previous is None or not previous.raw_storage_ref:
                raise AttachmentReprocessingConflict("reprocess_input_unavailable")
            next_number = await self._session.scalar(
                select(func.max(EvidenceSourceVersion.version_number)).where(
                    EvidenceSourceVersion.tenant_id == tenant_id,
                    EvidenceSourceVersion.source_id == source.source_id,
                )
            )
            version = EvidenceSourceVersion(
                tenant_id=tenant_id,
                source_id=source.source_id,
                version_number=int(next_number or 0) + 1,
                raw_storage_ref=previous.raw_storage_ref,
                submitted_mime_type=previous.submitted_mime_type,
                original_checksum=previous.original_checksum,
                processing_status="uploaded",
                supersedes_source_version_id=previous.source_version_id,
            )
            self._session.add(version)
            await self._session.flush()
            job = AttachmentProcessingJob(
                tenant_id=tenant_id,
                case_id=case_id,
                attachment_id=attachment.attachment_id,
                source_id=source.source_id,
                source_version_id=version.source_version_id,
                current_stage=ProcessingStage.MALWARE_SCAN.value,
            )
            self._session.add(job)
            await self._session.flush()
            attachment.pending_source_version_id = version.source_version_id
            attachment.processing_status = "uploaded"
            attachment.failure_code = None
            attachment.version += 1
            source.version += 1
            self._session.add(
                OutboxEvent(
                    tenant_id=tenant_id,
                    event_type="attachment.processing.requested",
                    reference_type="attachment_processing_job",
                    reference_id=job.processing_job_id,
                    routing_key="attachment_processing",
                    idempotency_key=f"attachment.processing.requested:{job.processing_job_id}",
                )
            )
            return AttachmentReprocessingResult(
                source_version_id=version.source_version_id,
                processing_job_id=job.processing_job_id,
            )

    # 1. 输入：调用方传入的 attachment。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 AttachmentReprocessingService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _is_reprocessable(attachment: CaseAttachment) -> bool:
        return attachment.processing_status == "legacy_reference" or (
            attachment.processing_status == "failed"
            and attachment.failure_code in RETRYABLE_FAILURE_CODES
        )
