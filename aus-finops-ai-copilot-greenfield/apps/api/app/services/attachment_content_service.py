"""Authorize only application-mediated reads of ready sanitized attachments."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.integrations.safe_document_reader import SafeDocumentReader
from apps.api.app.models.attachment import CaseAttachment
from apps.api.app.models.evidence import EvidenceSourceVersion


class AttachmentContentUnavailable(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SafeAttachmentContent:
    body: bytes
    media_type: str


class AttachmentContentService:
    """Loads only a verified sanitized version; raw object references are never read."""

    # 1. 输入：调用方传入的 self、session、reader。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentContentService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, *, session: AsyncSession, reader: SafeDocumentReader) -> None:
        self._session = session
        self._reader = reader

    # 1. 输入：调用方传入的 self、tenant_id、case_id、attachment_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentContentService 所属的业务约束。
    # 3. 输出：返回签名约定的 SafeAttachmentContent；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def read(
        self, *, tenant_id: UUID, case_id: UUID, attachment_id: UUID
    ) -> SafeAttachmentContent:
        attachment = await self._session.scalar(
            select(CaseAttachment).where(
                CaseAttachment.tenant_id == tenant_id,
                CaseAttachment.case_id == case_id,
                CaseAttachment.attachment_id == attachment_id,
            )
        )
        if attachment is None:
            raise AttachmentContentUnavailable("attachment_not_found")
        if attachment.processing_status not in {"ready", "ready_with_warning"}:
            raise AttachmentContentUnavailable("attachment_not_ready")
        if attachment.current_source_version_id is None:
            raise AttachmentContentUnavailable("sanitized_content_unavailable")
        version = await self._session.scalar(
            select(EvidenceSourceVersion).where(
                EvidenceSourceVersion.tenant_id == tenant_id,
                EvidenceSourceVersion.source_id == attachment.source_id,
                EvidenceSourceVersion.source_version_id == attachment.current_source_version_id,
                EvidenceSourceVersion.processing_status.in_(("ready", "ready_with_warning")),
            )
        )
        if version is None or not version.sanitized_storage_ref:
            raise AttachmentContentUnavailable("sanitized_content_unavailable")
        body = await self._reader.read_sanitized(sanitized_storage_ref=version.sanitized_storage_ref)
        return SafeAttachmentContent(
            body=body,
            media_type=version.detected_mime_type or "application/pdf",
        )
