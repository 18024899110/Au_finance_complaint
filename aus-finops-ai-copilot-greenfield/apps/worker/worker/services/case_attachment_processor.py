"""Safety-first orchestration for one Case attachment processing job.

The processor deliberately owns orchestration only. Storage transfer, database activation and
index planning are injected ports so a deployment cannot accidentally bypass tenant scope or the
single transaction that makes pages, chunks and index jobs authoritative together.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from apps.worker.worker.services.processing_job_runner import ProcessingOutcome
from packages.file_safety.clamav_client import ClamAvThreatDetected
from packages.file_safety.contracts import FileKind, FileSignature, OcrResult, SanitizationResult
from packages.file_safety.signature import require_supported_signature
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.parent_child_chunker import ChunkSet, ParentChildChunker
from packages.ingestion.safe_document_parser import ParsedSafeDocument, SafeDocumentParser
from packages.ingestion.untrusted_content import UntrustedContentConfig
from packages.schemas.attachment_types import ClaimedProcessingJob


class AttachmentProcessingInputPort(Protocol):
    # 1. 输入：调用方传入的 self、raw_storage_ref。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingInputPort 所属的业务约束。
    # 3. 输出：返回签名约定的 PreparedAttachmentInput；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def prepare_for_sanitizer(self, *, raw_storage_ref: str) -> PreparedAttachmentInput: ...

    # 1. 输入：调用方传入的 self、prepared。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingInputPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_prepared(self, *, prepared: PreparedAttachmentInput) -> None: ...


class AttachmentSourcePort(Protocol):
    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 AttachmentSourcePort 所属的业务约束。
    # 3. 输出：返回签名约定的 AttachmentSource；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def load_source(self, *, job: ClaimedProcessingJob) -> AttachmentSource: ...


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


class AttachmentAuthorityPort(Protocol):
    # 1. 输入：调用方传入的 self、job、document、chunks、sanitized、sanitized_storage_ref、signature、original_checksum。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentAuthorityPort 所属的业务约束。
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
    ) -> None: ...


class SanitizedAttachmentStore(Protocol):
    # 1. 输入：调用方传入的 self、job、sanitized_object_ref、expected_sha256。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 SanitizedAttachmentStore 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def persist_sanitized(
        self,
        *,
        job: ClaimedProcessingJob,
        sanitized_object_ref: str,
        expected_sha256: str,
    ) -> str: ...


@dataclass(frozen=True, slots=True)
class PreparedAttachmentInput:
    """A short-lived isolated-work reference; it is never written to queue payloads."""

    sanitizer_input_ref: str
    content: bytes


@dataclass(frozen=True, slots=True)
class AttachmentSource:
    raw_storage_ref: str
    declared_mime_type: str | None
    original_checksum: str | None


class CaseAttachmentProcessor:
    """Run the bounded safety and indexing preparation pipeline for one claimed job."""

    # 1. 输入：调用方传入的 self、source、input_port、malware_scanner、sanitizer、ocr、parser、chunker、authority、sanitized_store、preprocessing_config_version、chunking_config、untrusted_content_config。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 CaseAttachmentProcessor 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        source: AttachmentSourcePort,
        input_port: AttachmentProcessingInputPort,
        malware_scanner: MalwareScanner,
        sanitizer: DocumentSanitizer,
        ocr: DocumentOcr,
        parser: SafeDocumentParser,
        chunker: ParentChildChunker,
        authority: AttachmentAuthorityPort,
        sanitized_store: SanitizedAttachmentStore,
        preprocessing_config_version: str,
        chunking_config: ChunkingConfig,
        untrusted_content_config: UntrustedContentConfig,
    ) -> None:
        if not preprocessing_config_version.strip():
            raise ValueError("preprocessing_config_version is required")
        if chunking_config.version != chunking_config.search_projection_config_version:
            raise ValueError("chunk and search projection versions must be explicitly aligned")
        self._source = source
        self._input = input_port
        self._scanner = malware_scanner
        self._sanitizer = sanitizer
        self._ocr = ocr
        self._parser = parser
        self._chunker = chunker
        self._authority = authority
        self._sanitized_store = sanitized_store
        self._preprocessing_version = preprocessing_config_version
        self._chunking_config = chunking_config
        self._untrusted_config = untrusted_content_config

    # 1. 输入：调用方传入的 self、job、is_cancelled。
    # 2. 逻辑：处理一个受控的后台作业，并遵守 CaseAttachmentProcessor 所属的业务约束。
    # 3. 输出：返回签名约定的 ProcessingOutcome；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def process(
        self,
        job: ClaimedProcessingJob,
        *,
        is_cancelled: Callable[[], Awaitable[bool]],
    ) -> ProcessingOutcome:
        source = await self._source.load_source(job=job)
        prepared: PreparedAttachmentInput | None = None
        sanitized: SanitizationResult | None = None
        try:
            prepared = await self._input.prepare_for_sanitizer(raw_storage_ref=source.raw_storage_ref)
            if await is_cancelled():
                return ProcessingOutcome.CANCELLED
            signature = require_supported_signature(prepared.content, source.declared_mime_type)
            await self._scanner.scan_bytes(prepared.content)
            if await is_cancelled():
                return ProcessingOutcome.CANCELLED
            original_checksum = _sha256(prepared.content)
            if source.original_checksum is not None and source.original_checksum != original_checksum:
                return ProcessingOutcome.TERMINAL_FAILURE
            sanitized = await self._sanitizer.sanitize(
                input_object_ref=prepared.sanitizer_input_ref,
                expected_input_sha256=original_checksum,
                detected_kind=signature.kind,
                preprocessing_config_version=self._preprocessing_version,
            )
            sanitized_storage_ref = await self._sanitized_store.persist_sanitized(
                job=job,
                sanitized_object_ref=sanitized.sanitized_object_ref,
                expected_sha256=sanitized.output_sha256,
            )
            if await is_cancelled():
                return ProcessingOutcome.CANCELLED
            ocr_result = await self._ocr.extract(
                sanitized_object_ref=sanitized.sanitized_object_ref,
                expected_pdf_sha256=sanitized.output_sha256,
                expected_page_count=sanitized.page_count,
                preprocessing_config_version=self._preprocessing_version,
            )
            document = self._parser.parse(
                ocr_result=ocr_result,
                expected_page_count=sanitized.page_count,
                source_checksum=sanitized.output_sha256,
                untrusted_content_config=self._untrusted_config,
            )
            if await is_cancelled():
                return ProcessingOutcome.CANCELLED
            chunks = self._chunker.chunk(
                tenant_id=job.tenant_id,
                source_version_id=job.source_version_id,
                pages=document.pages,
                config=self._chunking_config,
            )
            if not chunks.children:
                return ProcessingOutcome.TERMINAL_FAILURE
            if await is_cancelled():
                return ProcessingOutcome.CANCELLED
            await self._authority.persist_pages_and_plan_index(
                job=job,
                document=document,
                chunks=chunks,
                sanitized=sanitized,
                sanitized_storage_ref=sanitized_storage_ref,
                signature=signature,
                original_checksum=original_checksum,
            )
            return ProcessingOutcome.COMPLETED
        except ClamAvThreatDetected:
            return ProcessingOutcome.TERMINAL_FAILURE
        except (ValueError, KeyError):
            return ProcessingOutcome.TERMINAL_FAILURE
        except Exception:
            return ProcessingOutcome.RETRYABLE_FAILURE
        finally:
            if prepared is not None:
                await self._input.discard_prepared(prepared=prepared)


# 1. 输入：调用方传入的 content。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _sha256(content: bytes) -> str:
    import hashlib

    return hashlib.sha256(content).hexdigest()
