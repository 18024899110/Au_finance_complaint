"""Atomically persist sanitized pages and enforce the active Case page limit."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.attachments.limits import resolve_attachment_limits
from apps.api.app.models.attachment import SourcePage
from apps.api.app.models.evidence import EvidenceSourceVersion
from apps.api.app.repositories.attachment_repository import AttachmentRepository
from packages.ingestion.safe_document_parser import ParsedSafeDocument
from packages.schemas.attachment_types import (
    AttachmentFailureCode,
    AttachmentLimits,
    ExtractionQuality,
)


class AttachmentPageActivationRejected(RuntimeError):
    """The requested source version is not the attachment's active pending version."""


@dataclass(frozen=True, slots=True)
class AttachmentPageActivationRequest:
    tenant_id: UUID
    case_id: UUID
    attachment_id: UUID
    source_version_id: UUID
    sanitized_storage_ref: str
    sanitized_checksum: str
    processing_config_version: str
    parsed_document: ParsedSafeDocument
    tenant_limits: AttachmentLimits | None = None


@dataclass(frozen=True, slots=True)
class AttachmentPageActivationResult:
    activated: bool
    rejected_for_page_limit: bool
    page_count: int
    extraction_quality: ExtractionQuality | None


class AttachmentPageActivationService:
    """Makes page persistence and page-budget admission one authoritative transaction."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentPageActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._attachments = AttachmentRepository(session)

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentPageActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 AttachmentPageActivationResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def activate(
        self, *, request: AttachmentPageActivationRequest
    ) -> AttachmentPageActivationResult:
        async with self._session.begin():
            return await self.activate_in_transaction(request=request)

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentPageActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 AttachmentPageActivationResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def activate_in_transaction(
        self, *, request: AttachmentPageActivationRequest
    ) -> AttachmentPageActivationResult:
        """Activate pages in an already-open business transaction.

        The caller uses this when chunk records, durable index jobs and Outbox delivery must be
        committed atomically with the page state. It intentionally does not open a nested
        transaction.
        """
        limits = resolve_attachment_limits(tenant_candidate=request.tenant_limits)
        budget = await self._attachments.lock_case_attachment_budget(
            tenant_id=request.tenant_id,
            case_id=request.case_id,
        )
        attachment = await self._attachments.get_for_update(
            tenant_id=request.tenant_id,
            case_id=request.case_id,
            attachment_id=request.attachment_id,
        )
        source_version = await self._lock_source_version(request=request)
        if (
            attachment is None
            or attachment.pending_source_version_id != request.source_version_id
            or attachment.source_id != source_version.source_id
        ):
            raise AttachmentPageActivationRejected("attachment does not own the pending source version")
        page_count = len(request.parsed_document.pages)
        current_pages = budget.total_pages - (attachment.authoritative_page_count or 0)
        if current_pages + page_count > limits.max_case_pages:
            attachment.lifecycle_status = "rejected_limit"
            attachment.processing_status = "failed"
            attachment.failure_code = AttachmentFailureCode.CASE_PAGE_LIMIT.value
            source_version.processing_status = "failed"
            return AttachmentPageActivationResult(
                activated=False,
                rejected_for_page_limit=True,
                page_count=page_count,
                extraction_quality=None,
            )

        quality = _aggregate_quality(request.parsed_document)
        await self._persist_pages_once(request=request, source_id=source_version.source_id)
        source_version.sanitized_storage_ref = request.sanitized_storage_ref
        source_version.sanitized_checksum = request.sanitized_checksum
        source_version.page_count = page_count
        source_version.extraction_quality = quality.value
        source_version.processing_config_version = request.processing_config_version
        source_version.processing_status = "indexing"
        attachment.authoritative_page_count = page_count
        attachment.extraction_quality = quality.value
        attachment.processing_status = "indexing"
        return AttachmentPageActivationResult(
            activated=True,
            rejected_for_page_limit=False,
            page_count=page_count,
            extraction_quality=quality,
        )

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentPageActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceSourceVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lock_source_version(
        self, *, request: AttachmentPageActivationRequest
    ) -> EvidenceSourceVersion:
        source_version = await self._session.scalar(
            select(EvidenceSourceVersion)
            .where(
                EvidenceSourceVersion.tenant_id == request.tenant_id,
                EvidenceSourceVersion.source_version_id == request.source_version_id,
            )
            .with_for_update()
        )
        if source_version is None:
            raise AttachmentPageActivationRejected("source version is unavailable")
        return source_version

    # 1. 输入：调用方传入的 self、request、source_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentPageActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _persist_pages_once(self, *, request: AttachmentPageActivationRequest, source_id: UUID) -> None:
        existing = await self._session.scalars(
            select(SourcePage)
            .where(
                SourcePage.tenant_id == request.tenant_id,
                SourcePage.source_version_id == request.source_version_id,
            )
            .order_by(SourcePage.page_number)
        )
        persisted = tuple(existing.all())
        if persisted:
            expected = request.parsed_document.pages
            if len(persisted) != len(expected) or any(
                stored.canonical_text_hash != page.canonical_text_hash
                or stored.search_text_hash != page.search_text_hash
                for stored, page in zip(persisted, expected, strict=True)
            ):
                raise AttachmentPageActivationRejected("persisted page content does not match retry input")
            return
        self._session.add_all(
            SourcePage(
                tenant_id=request.tenant_id,
                case_id=request.case_id,
                source_id=source_id,
                source_version_id=request.source_version_id,
                page_number=page.page_number,
                canonical_text=page.canonical_text,
                search_text=page.search_text,
                canonical_text_hash=page.canonical_text_hash,
                search_text_hash=page.search_text_hash,
                quality=page.quality.quality.value,
                score=page.quality.score,
                ocr_engine=page.quality.engine,
                ocr_engine_version=page.quality.engine_version,
                preprocessing_config_version=page.quality.preprocessing_config_version,
                processing_manifest_ref=page.quality.processing_manifest_ref,
                processed_at=page.quality.processed_at,
                structure_locator=page.structure_locator,
            )
            for page in request.parsed_document.pages
        )

# 1. 输入：调用方传入的 document。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExtractionQuality；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _aggregate_quality(document: ParsedSafeDocument) -> ExtractionQuality:
    if any(page.quality.quality is ExtractionQuality.LOW_CONFIDENCE_OCR for page in document.pages):
        return ExtractionQuality.LOW_CONFIDENCE_OCR
    return ExtractionQuality.NORMAL
