"""Promote exactly one reconciled pending attachment version to readiness."""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.attachment import CaseAttachment
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion


class AttachmentReadinessService:
    """Own the pending-to-current transition after source reconciliation.

    The caller must already have proven the manifest and completed the matching index Job CAS in
    the surrounding transaction. This service refuses all stale or replaced pending versions.
    """

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentReadinessService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、source_id、source_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentReadinessService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def promote(
        self,
        *,
        tenant_id: UUID,
        source_id: UUID,
        source_version_id: UUID,
    ) -> bool:
        attachment = await self._session.scalar(
            select(CaseAttachment)
            .where(
                CaseAttachment.tenant_id == tenant_id,
                CaseAttachment.source_id == source_id,
                CaseAttachment.pending_source_version_id == source_version_id,
                CaseAttachment.lifecycle_status == "active",
                CaseAttachment.processing_status == "indexing",
            )
            .with_for_update()
        )
        source_version = await self._session.scalar(
            select(EvidenceSourceVersion)
            .where(
                EvidenceSourceVersion.tenant_id == tenant_id,
                EvidenceSourceVersion.source_id == source_id,
                EvidenceSourceVersion.source_version_id == source_version_id,
                EvidenceSourceVersion.processing_status == "indexing",
            )
            .with_for_update()
        )
        if attachment is None or source_version is None:
            return False
        source = await self._session.scalar(
            select(EvidenceSource)
            .where(
                EvidenceSource.tenant_id == tenant_id,
                EvidenceSource.source_id == source_id,
                EvidenceSource.current_source_version_id == attachment.current_source_version_id,
                EvidenceSource.lifecycle_status == "active",
            )
            .with_for_update()
        )
        if source is None:
            return False
        ready_status = (
            "ready_with_warning"
            if attachment.extraction_quality == "low_confidence_ocr"
            else "ready"
        )
        attachment.processing_status = ready_status
        attachment.current_source_version_id = source_version_id
        attachment.pending_source_version_id = None
        attachment.warning_codes = (
            ["low_confidence_ocr"] if ready_status == "ready_with_warning" else []
        )
        source_version.processing_status = ready_status
        source.current_source_version_id = source_version_id
        return True
