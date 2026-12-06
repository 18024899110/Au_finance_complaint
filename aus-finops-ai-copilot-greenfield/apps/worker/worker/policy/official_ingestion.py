"""Safe, platform-scoped ingestion for fetched official policy sources."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.attachment import SourceChunk, SourceChunkRelation, SourcePage
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.official_source import OfficialSnapshot, OfficialSourceAllowlist
from apps.api.app.services.official_snapshot_service import (
    OfficialSnapshotConflict,
    OfficialSnapshotService,
)
from apps.worker.worker.policy.sync_runner import (
    OfficialSyncIngestion,
    OfficialSyncLease,
    OfficialSyncProcessingOutcome,
    OfficialSyncProcessingResult,
)
from packages.file_safety.clamav_client import ClamAvThreatDetected, ClamAvUnavailable
from packages.file_safety.contracts import FileKind, FileSignature, OcrResult, SanitizationResult
from packages.file_safety.ocr_client import OcrUnavailable
from packages.file_safety.sanitizer_client import SanitizerUnavailable
from packages.file_safety.signature import require_supported_signature
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.parent_child_chunker import ChunkSet, ParentChildChunker
from packages.ingestion.safe_document_parser import ParsedSafeDocument, SafeDocumentParser
from packages.ingestion.untrusted_content import UntrustedContentConfig
from packages.policy_sources.contracts import ApprovedOfficialSource, OfficialFetchResult
from packages.policy_sources.snapshot_diff import SnapshotSectionHash, SnapshotStructure
from packages.schemas.attachment_types import ExtractionQuality
from packages.schemas.ownership_types import KnowledgeScopeKind


class OfficialSourceIngestionError(RuntimeError):
    """A fetched official source cannot become authoritative platform content."""


class OfficialSourceIngestionCancelled(RuntimeError):
    """Cancellation was observed before authority finalization."""


@dataclass(frozen=True, slots=True)
class QuarantinedOfficialContent:
    """Privileged storage projection; the Worker never receives a storage key."""

    content: bytes
    sanitizer_input_ref: str


@dataclass(frozen=True, slots=True)
class SafeOfficialDocument:
    original_checksum: str
    sanitized_storage_ref: str
    sanitized_checksum: str
    detected_mime_type: str
    processing_config_version: str
    parsed_document: ParsedSafeDocument


@dataclass(frozen=True, slots=True)
class OfficialSnapshotApplicability:
    effective_from: date
    effective_to: date | None = None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSnapshotApplicability 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("official snapshot effective_to must not precede effective_from")


class OfficialQuarantineContentPort(Protocol):
    # 1. 输入：调用方传入的 self、body_stream_ref。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialQuarantineContentPort 所属的业务约束。
    # 3. 输出：返回签名约定的 QuarantinedOfficialContent；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def read_for_safe_processing(self, *, body_stream_ref: UUID) -> QuarantinedOfficialContent: ...

    # 1. 输入：调用方传入的 self、body_stream_ref。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialQuarantineContentPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_quarantine(self, *, body_stream_ref: UUID) -> None: ...

    # 1. 输入：调用方传入的 self、sanitized_storage_ref。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialQuarantineContentPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_sanitized(self, *, sanitized_storage_ref: str) -> None: ...


class MalwareScanner(Protocol):
    # 1. 输入：调用方传入的 self、content。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MalwareScanner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def scan_bytes(self, content: bytes) -> None: ...


class DocumentSanitizer(Protocol):
    # 1. 输入：调用方传入的 self、input_object_ref、expected_input_sha256、detected_kind、preprocessing_config_version。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 DocumentSanitizer 所属的业务约束。
    # 3. 输出：返回签名约定的 SanitizationResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def sanitize(
        self,
        *,
        input_object_ref: str,
        expected_input_sha256: str,
        detected_kind: FileKind,
        preprocessing_config_version: str,
    ) -> SanitizationResult: ...


class DocumentOcr(Protocol):
    # 1. 输入：调用方传入的 self、sanitized_object_ref、expected_pdf_sha256、expected_page_count、preprocessing_config_version。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 DocumentOcr 所属的业务约束。
    # 3. 输出：返回签名约定的 OcrResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def extract(
        self,
        *,
        sanitized_object_ref: str,
        expected_pdf_sha256: str,
        expected_page_count: int,
        preprocessing_config_version: str,
    ) -> OcrResult: ...


class OfficialSnapshotMetadataProvider(Protocol):
    """Supplies controlled effective dates; Workers must not invent them."""

    # 1. 输入：调用方传入的 self、source、document。
    # 2. 逻辑：解析并确定领域结论，并遵守 OfficialSnapshotMetadataProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSnapshotApplicability；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def resolve(
        self,
        *,
        source: ApprovedOfficialSource,
        document: ParsedSafeDocument,
    ) -> OfficialSnapshotApplicability: ...


class OfficialSnapshotRegistrar(Protocol):
    # 1. 输入：调用方传入的 self、source_id、source_version_id、effective_from、effective_to、candidate_structure、previous_structure。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSnapshotRegistrar 所属的业务约束。
    # 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def register_changed_snapshot(
        self,
        *,
        source_id: UUID,
        source_version_id: UUID,
        effective_from: date,
        effective_to: date | None,
        candidate_structure: SnapshotStructure,
        previous_structure: SnapshotStructure | None,
    ) -> object: ...


class Plan03OfficialSourceSafetyPipeline:
    """Concrete Plan 03 ClamAV, CDR, OCR, and Canonical Page composition."""

    # 1. 输入：调用方传入的 self、quarantine、malware_scanner、sanitizer、ocr、parser、preprocessing_config_version、untrusted_content_config。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Plan03OfficialSourceSafetyPipeline 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        quarantine: OfficialQuarantineContentPort,
        malware_scanner: MalwareScanner,
        sanitizer: DocumentSanitizer,
        ocr: DocumentOcr,
        parser: SafeDocumentParser,
        preprocessing_config_version: str,
        untrusted_content_config: UntrustedContentConfig,
    ) -> None:
        if not preprocessing_config_version.strip():
            raise ValueError("official source preprocessing_config_version is required")
        self._quarantine = quarantine
        self._malware_scanner = malware_scanner
        self._sanitizer = sanitizer
        self._ocr = ocr
        self._parser = parser
        self._preprocessing_config_version = preprocessing_config_version
        self._untrusted_content_config = untrusted_content_config

    # 1. 输入：调用方传入的 self、fetched、is_cancelled。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Plan03OfficialSourceSafetyPipeline 所属的业务约束。
    # 3. 输出：返回签名约定的 SafeOfficialDocument；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def safely_process(
        self,
        *,
        fetched: OfficialFetchResult,
        is_cancelled: Callable[[], Awaitable[bool]],
    ) -> SafeOfficialDocument:
        if fetched.not_modified or fetched.body_stream_ref is None:
            raise OfficialSourceIngestionError("official_source_missing_fetched_body")
        material = await self._quarantine.read_for_safe_processing(body_stream_ref=fetched.body_stream_ref)
        if not material.content or not material.sanitizer_input_ref:
            raise OfficialSourceIngestionError("official_source_quarantine_content_unavailable")
        await _raise_if_cancelled(is_cancelled)
        signature = _verified_signature(content=material.content, fetched=fetched)
        original_checksum = _sha256(material.content)
        await self._malware_scanner.scan_bytes(material.content)
        await _raise_if_cancelled(is_cancelled)
        sanitized = await self._sanitizer.sanitize(
            input_object_ref=material.sanitizer_input_ref,
            expected_input_sha256=original_checksum,
            detected_kind=signature.kind,
            preprocessing_config_version=self._preprocessing_config_version,
        )
        await _raise_if_cancelled(is_cancelled)
        ocr_result = await self._ocr.extract(
            sanitized_object_ref=sanitized.sanitized_object_ref,
            expected_pdf_sha256=sanitized.output_sha256,
            expected_page_count=sanitized.page_count,
            preprocessing_config_version=self._preprocessing_config_version,
        )
        await _raise_if_cancelled(is_cancelled)
        parsed = self._parser.parse(
            ocr_result=ocr_result,
            expected_page_count=sanitized.page_count,
            source_checksum=sanitized.output_sha256,
            untrusted_content_config=self._untrusted_content_config,
        )
        return SafeOfficialDocument(
            original_checksum=original_checksum,
            sanitized_storage_ref=sanitized.sanitized_object_ref,
            sanitized_checksum=sanitized.output_sha256,
            detected_mime_type=signature.detected_mime_type,
            processing_config_version=self._preprocessing_config_version,
            parsed_document=parsed,
        )

    # 1. 输入：调用方传入的 self、body_stream_ref。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Plan03OfficialSourceSafetyPipeline 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_quarantine(self, *, body_stream_ref: UUID) -> None:
        await self._quarantine.discard_quarantine(body_stream_ref=body_stream_ref)

    # 1. 输入：调用方传入的 self、document。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Plan03OfficialSourceSafetyPipeline 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_sanitized(self, *, document: SafeOfficialDocument) -> None:
        await self._quarantine.discard_sanitized(sanitized_storage_ref=document.sanitized_storage_ref)


class OfficialSourceSafetyPipeline(Protocol):
    # 1. 输入：调用方传入的 self、fetched、is_cancelled。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafetyPipeline 所属的业务约束。
    # 3. 输出：返回签名约定的 SafeOfficialDocument；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def safely_process(
        self,
        *,
        fetched: OfficialFetchResult,
        is_cancelled: Callable[[], Awaitable[bool]],
    ) -> SafeOfficialDocument: ...

    # 1. 输入：调用方传入的 self、body_stream_ref。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafetyPipeline 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_quarantine(self, *, body_stream_ref: UUID) -> None: ...

    # 1. 输入：调用方传入的 self、document。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafetyPipeline 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_sanitized(self, *, document: SafeOfficialDocument) -> None: ...


@dataclass(frozen=True, slots=True)
class OfficialSourceIngestionConfig:
    chunking: ChunkingConfig


class OfficialSourceSafeIngestionAdapter(OfficialSyncIngestion):
    """Persists only safely processed, platform-global official source records."""

    # 1. 输入：调用方传入的 self、session、safety_pipeline、chunker、snapshot_metadata、config、snapshot_service。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        session: AsyncSession,
        safety_pipeline: OfficialSourceSafetyPipeline,
        chunker: ParentChildChunker,
        snapshot_metadata: OfficialSnapshotMetadataProvider,
        config: OfficialSourceIngestionConfig,
        snapshot_service: OfficialSnapshotRegistrar | None = None,
    ) -> None:
        self._session = session
        self._safety_pipeline = safety_pipeline
        self._chunker = chunker
        self._snapshot_metadata = snapshot_metadata
        self._config = config
        self._snapshot_service = snapshot_service or OfficialSnapshotService(session)

    # 1. 输入：调用方传入的 self、lease、source、fetched、is_cancelled。
    # 2. 逻辑：处理一个受控的后台作业，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncProcessingResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def process_fetched(
        self,
        *,
        lease: OfficialSyncLease,
        source: ApprovedOfficialSource,
        fetched: OfficialFetchResult,
        is_cancelled: Callable[[], Awaitable[bool]],
    ) -> OfficialSyncProcessingResult:
        if source.source_id != lease.source_id or source.config_version != lease.source_config_version:
            return _terminal("official_source_configuration_stale")
        if fetched.not_modified or fetched.body_stream_ref is None:
            return _terminal("official_source_missing_fetched_body")
        if await is_cancelled():
            await self.discard_fetched(fetched=fetched)
            return OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.CANCELLED)

        document: SafeOfficialDocument | None = None
        try:
            document = await self._safety_pipeline.safely_process(
                fetched=fetched, is_cancelled=is_cancelled
            )
            if await is_cancelled():
                await self._discard_all(fetched=fetched, document=document)
                return OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.CANCELLED)
            applicability = await self._snapshot_metadata.resolve(source=source, document=document.parsed_document)
            if await is_cancelled():
                await self._discard_all(fetched=fetched, document=document)
                return OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.CANCELLED)
            source_version_id = await self._persist_platform_document(lease=lease, document=document)
            if await is_cancelled():
                return OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.CANCELLED)
            previous = await self._previous_structure(source_id=lease.source_id)
            await self._session.rollback()
            await self._snapshot_service.register_changed_snapshot(
                source_id=lease.source_id,
                source_version_id=source_version_id,
                effective_from=applicability.effective_from,
                effective_to=applicability.effective_to,
                candidate_structure=_candidate_structure(document=document, applicability=applicability),
                previous_structure=previous,
            )
        except OfficialSourceIngestionCancelled:
            if document is not None:
                await self._discard_all(fetched=fetched, document=document)
            else:
                await self.discard_fetched(fetched=fetched)
            return OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.CANCELLED)
        except (ClamAvUnavailable, SanitizerUnavailable, OcrUnavailable):
            await self._discard_after_failure(fetched=fetched, document=document)
            return _retryable("official_source_safety_dependency_unavailable")
        except (ClamAvThreatDetected, ValueError, OfficialSourceIngestionError):
            await self._discard_after_failure(fetched=fetched, document=document)
            return _terminal("official_source_safe_processing_rejected")
        except OfficialSnapshotConflict:
            return _terminal("official_source_snapshot_registration_failed")
        except Exception:
            await self._discard_after_failure(fetched=fetched, document=document)
            return _retryable("official_source_ingestion_unavailable")
        return OfficialSyncProcessingResult(
            OfficialSyncProcessingOutcome.COMPLETED, content_hash=document.sanitized_checksum
        )

    # 1. 输入：调用方传入的 self、fetched。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_fetched(self, *, fetched: OfficialFetchResult) -> None:
        if fetched.body_stream_ref is not None:
            await self._safety_pipeline.discard_quarantine(body_stream_ref=fetched.body_stream_ref)

    # 1. 输入：调用方传入的 self、lease、document。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _persist_platform_document(
        self, *, lease: OfficialSyncLease, document: SafeOfficialDocument
    ) -> UUID:
        try:
            config_id = UUID(lease.source_config_version)
        except ValueError as error:
            raise OfficialSourceIngestionError("official_source_configuration_invalid") from error
        async with self._session.begin():
            allowlist = await self._session.scalar(
                select(OfficialSourceAllowlist)
                .where(
                    OfficialSourceAllowlist.source_id == lease.source_id,
                    OfficialSourceAllowlist.lifecycle_status == "active",
                    OfficialSourceAllowlist.current_allowlist_version_id == config_id,
                )
                .with_for_update()
            )
            if allowlist is None:
                raise OfficialSourceIngestionError("official_source_configuration_stale")
            source = await self._source_for_update(source_id=lease.source_id)
            existing = await self._existing_version(
                source_id=lease.source_id, sanitized_checksum=document.sanitized_checksum
            )
            if existing is not None:
                await self._assert_existing_projection(source_version_id=existing.source_version_id)
                return existing.source_version_id
            if source is None:
                self._session.add(
                    EvidenceSource(
                        source_id=lease.source_id,
                        scope_kind=KnowledgeScopeKind.PLATFORM.value,
                        tenant_id=None,
                        case_id=None,
                        source_kind="official_regulator",
                        source_role="official_regulator",
                        lifecycle_status="active",
                        created_by_type="system",
                        created_by_id=None,
                        version=1,
                    )
                )
                await self._session.flush()
            source_version_id = uuid4()
            quality = _aggregate_quality(document.parsed_document)
            self._session.add(
                EvidenceSourceVersion(
                    source_version_id=source_version_id,
                    source_id=lease.source_id,
                    scope_kind=KnowledgeScopeKind.PLATFORM.value,
                    tenant_id=None,
                    version_number=await self._next_version_number(source_id=lease.source_id),
                    raw_storage_ref=None,
                    sanitized_storage_ref=document.sanitized_storage_ref,
                    detected_mime_type=document.detected_mime_type,
                    original_checksum=document.original_checksum,
                    sanitized_checksum=document.sanitized_checksum,
                    page_count=len(document.parsed_document.pages),
                    processing_status=(
                        "ready_with_warning"
                        if quality is ExtractionQuality.LOW_CONFIDENCE_OCR
                        else "ready"
                    ),
                    extraction_quality=quality.value,
                    processing_config_version=document.processing_config_version,
                    supersedes_source_version_id=None,
                )
            )
            await self._persist_pages(
                source_id=lease.source_id,
                source_version_id=source_version_id,
                document=document.parsed_document,
            )
            chunks = self._chunker.chunk_platform(
                source_id=lease.source_id,
                source_version_id=source_version_id,
                pages=document.parsed_document.pages,
                config=self._config.chunking,
            )
            if not chunks.children:
                raise OfficialSourceIngestionError("official_source_has_no_searchable_chunks")
            await self._persist_chunks(
                source_id=lease.source_id, source_version_id=source_version_id, chunks=chunks
            )
            await self._session.flush()
            return source_version_id

    # 1. 输入：调用方传入的 self、source_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceSource | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _source_for_update(self, *, source_id: UUID) -> EvidenceSource | None:
        source = await self._session.get(EvidenceSource, source_id, with_for_update=True)
        if source is None:
            return None
        if (
            source.scope_kind != KnowledgeScopeKind.PLATFORM.value
            or source.tenant_id is not None
            or source.case_id is not None
            or source.source_kind != "official_regulator"
            or source.source_role != "official_regulator"
            or source.lifecycle_status != "active"
        ):
            raise OfficialSourceIngestionError("official_source_identity_invalid")
        return source

    # 1. 输入：调用方传入的 self、source_id、sanitized_checksum。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceSourceVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _existing_version(
        self, *, source_id: UUID, sanitized_checksum: str
    ) -> EvidenceSourceVersion | None:
        value = await self._session.scalar(
            select(EvidenceSourceVersion)
            .where(
                EvidenceSourceVersion.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                EvidenceSourceVersion.tenant_id.is_(None),
                EvidenceSourceVersion.source_id == source_id,
                EvidenceSourceVersion.sanitized_checksum == sanitized_checksum,
            )
            .with_for_update()
        )
        return value if isinstance(value, EvidenceSourceVersion) else None

    # 1. 输入：调用方传入的 self、source_version_id。
    # 2. 逻辑：断言必要前置条件，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _assert_existing_projection(self, *, source_version_id: UUID) -> None:
        pages = await self._session.scalar(
            select(func.count()).select_from(SourcePage).where(
                SourcePage.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                SourcePage.tenant_id.is_(None),
                SourcePage.source_version_id == source_version_id,
            )
        )
        children = await self._session.scalar(
            select(func.count()).select_from(SourceChunk).where(
                SourceChunk.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                SourceChunk.tenant_id.is_(None),
                SourceChunk.source_version_id == source_version_id,
                SourceChunk.chunk_kind == "child",
            )
        )
        if not pages or not children:
            raise OfficialSourceIngestionError("official_source_projection_incomplete")

    # 1. 输入：调用方传入的 self、source_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _next_version_number(self, *, source_id: UUID) -> int:
        latest = await self._session.scalar(
            select(func.max(EvidenceSourceVersion.version_number)).where(
                EvidenceSourceVersion.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                EvidenceSourceVersion.tenant_id.is_(None),
                EvidenceSourceVersion.source_id == source_id,
            )
        )
        return int(latest or 0) + 1

    # 1. 输入：调用方传入的 self、source_id、source_version_id、document。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _persist_pages(
        self, *, source_id: UUID, source_version_id: UUID, document: ParsedSafeDocument
    ) -> None:
        self._session.add_all(
            SourcePage(
                scope_kind=KnowledgeScopeKind.PLATFORM.value,
                tenant_id=None,
                case_id=None,
                source_id=source_id,
                source_version_id=source_version_id,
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
            for page in document.pages
        )

    # 1. 输入：调用方传入的 self、source_id、source_version_id、chunks。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _persist_chunks(
        self, *, source_id: UUID, source_version_id: UUID, chunks: ChunkSet
    ) -> None:
        self._session.add_all(
            SourceChunk(
                chunk_id=parent.chunk_id,
                scope_kind=KnowledgeScopeKind.PLATFORM.value,
                tenant_id=None,
                case_id=None,
                source_id=source_id,
                source_version_id=source_version_id,
                chunk_kind="parent",
                parent_chunk_id=None,
                ordinal=parent.ordinal,
                canonical_text=parent.canonical_text,
                search_text=parent.search_text,
                canonical_text_hash=_sha256(parent.canonical_text),
                search_text_hash=_sha256(parent.search_text),
                token_count=parent.token_count,
                first_page_number=parent.first_page_number,
                last_page_number=parent.last_page_number,
                locator=parent.locator,
                extraction_quality=parent.extraction_quality.value,
                chunk_config_version=self._config.chunking.version,
                search_projection_config_version=self._config.chunking.search_projection_config_version,
            )
            for parent in chunks.parents
        )
        self._session.add_all(
            SourceChunk(
                chunk_id=child.chunk_id,
                scope_kind=KnowledgeScopeKind.PLATFORM.value,
                tenant_id=None,
                case_id=None,
                source_id=source_id,
                source_version_id=source_version_id,
                chunk_kind="child",
                parent_chunk_id=child.parent_chunk_id,
                ordinal=child.ordinal,
                canonical_text=child.canonical_text,
                search_text=child.search_text,
                canonical_text_hash=_sha256(child.canonical_text),
                search_text_hash=_sha256(child.search_text),
                token_count=child.token_count,
                first_page_number=child.first_page_number,
                last_page_number=child.last_page_number,
                locator=child.locator,
                extraction_quality=child.extraction_quality.value,
                chunk_config_version=self._config.chunking.version,
                search_projection_config_version=self._config.chunking.search_projection_config_version,
            )
            for child in chunks.children
        )
        self._session.add_all(
            SourceChunkRelation(
                scope_kind=KnowledgeScopeKind.PLATFORM.value,
                tenant_id=None,
                source_version_id=source_version_id,
                from_chunk_id=child.parent_chunk_id,
                to_chunk_id=child.chunk_id,
                relation_type="parent_of",
            )
            for child in chunks.children
        )

    # 1. 输入：调用方传入的 self、source_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 SnapshotStructure | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _previous_structure(self, *, source_id: UUID) -> SnapshotStructure | None:
        source = await self._session.get(OfficialSourceAllowlist, source_id)
        if source is None or source.current_snapshot_id is None:
            return None
        snapshot = await self._session.get(OfficialSnapshot, source.current_snapshot_id)
        if snapshot is None:
            raise OfficialSourceIngestionError("official_source_current_snapshot_missing")
        pages = (
            await self._session.scalars(
                select(SourcePage)
                .where(
                    SourcePage.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                    SourcePage.tenant_id.is_(None),
                    SourcePage.source_version_id == snapshot.source_version_id,
                )
                .order_by(SourcePage.page_number)
            )
        ).all()
        if not pages:
            raise OfficialSourceIngestionError("official_source_current_snapshot_pages_missing")
        return SnapshotStructure(
            sections=tuple(
                SnapshotSectionHash(
                    section_key=f"page:{page.page_number}", content_hash=page.canonical_text_hash
                )
                for page in pages
            ),
            effective_from=snapshot.effective_from,
            effective_to=snapshot.effective_to,
        )

    # 1. 输入：调用方传入的 self、fetched、document。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _discard_all(self, *, fetched: OfficialFetchResult, document: SafeOfficialDocument) -> None:
        await self.discard_fetched(fetched=fetched)
        await self._safety_pipeline.discard_sanitized(document=document)

    # 1. 输入：调用方传入的 self、fetched、document。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSourceSafeIngestionAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _discard_after_failure(
        self, *, fetched: OfficialFetchResult, document: SafeOfficialDocument | None
    ) -> None:
        if document is None:
            await self.discard_fetched(fetched=fetched)
        else:
            await self._discard_all(fetched=fetched, document=document)


# 1. 输入：调用方传入的 content、fetched。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 FileSignature；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _verified_signature(*, content: bytes, fetched: OfficialFetchResult) -> FileSignature:
    signature = require_supported_signature(content, declared_mime_type=fetched.content_type)
    if signature.detected_mime_type != fetched.content_type:
        raise OfficialSourceIngestionError("official_source_content_type_mismatch")
    return signature


# 1. 输入：调用方传入的 is_cancelled。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def _raise_if_cancelled(is_cancelled: Callable[[], Awaitable[bool]]) -> None:
    if await is_cancelled():
        raise OfficialSourceIngestionCancelled()


# 1. 输入：调用方传入的 document、applicability。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 SnapshotStructure；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _candidate_structure(
    *, document: SafeOfficialDocument, applicability: OfficialSnapshotApplicability
) -> SnapshotStructure:
    return SnapshotStructure(
        sections=tuple(
            SnapshotSectionHash(
                section_key=f"page:{page.page_number}", content_hash=page.canonical_text_hash
            )
            for page in document.parsed_document.pages
        ),
        effective_from=applicability.effective_from,
        effective_to=applicability.effective_to,
        safety_finding_codes=(
            ("untrusted_instruction_content",)
            if document.parsed_document.untrusted_content_findings
            else ()
        ),
    )


# 1. 输入：调用方传入的 document。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExtractionQuality；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _aggregate_quality(document: ParsedSafeDocument) -> ExtractionQuality:
    if any(page.quality.quality is ExtractionQuality.LOW_CONFIDENCE_OCR for page in document.pages):
        return ExtractionQuality.LOW_CONFIDENCE_OCR
    return ExtractionQuality.NORMAL


# 1. 输入：调用方传入的 error_code。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialSyncProcessingResult；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _retryable(error_code: str) -> OfficialSyncProcessingResult:
    return OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.RETRYABLE_FAILURE, error_code)


# 1. 输入：调用方传入的 error_code。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialSyncProcessingResult；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _terminal(error_code: str) -> OfficialSyncProcessingResult:
    return OfficialSyncProcessingResult(OfficialSyncProcessingOutcome.TERMINAL_FAILURE, error_code)


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _sha256(value: str | bytes) -> str:
    data = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(data).hexdigest()
