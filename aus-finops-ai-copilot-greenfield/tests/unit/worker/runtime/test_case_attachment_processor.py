from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from apps.worker.worker.services.case_attachment_processor import (
    AttachmentSource,
    CaseAttachmentProcessor,
    PreparedAttachmentInput,
)
from apps.worker.worker.services.processing_job_runner import ProcessingOutcome
from packages.file_safety.contracts import OcrPage, OcrResult, PageOcrQuality, SanitizationResult
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.parent_child_chunker import ParentChildChunker, Tokenizer
from packages.ingestion.safe_document_parser import SafeDocumentParser
from packages.ingestion.untrusted_content import UntrustedContentConfig
from packages.schemas.attachment_types import ClaimedProcessingJob, ProcessingStage


class _Tokenizer(Tokenizer):
    identity = "test-tokenizer-v1"

    def count(self, text: str) -> int:
        return len(text.split())


class _Source:
    async def load_source(self, *, job: ClaimedProcessingJob) -> AttachmentSource:
        return AttachmentSource("quarantine/object", "text/plain", None)


class _Input:
    def __init__(self, content: bytes) -> None:
        self.content = content
        self.discarded = False

    async def prepare_for_sanitizer(self, *, raw_storage_ref: str) -> PreparedAttachmentInput:
        assert raw_storage_ref == "quarantine/object"
        return PreparedAttachmentInput("inbox/object", self.content)

    async def discard_prepared(self, *, prepared: PreparedAttachmentInput) -> None:
        self.discarded = True


class _Scanner:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def scan_bytes(self, content: bytes) -> None:
        if self.error:
            raise self.error


class _Sanitizer:
    async def sanitize(self, **kwargs: object) -> SanitizationResult:
        return SanitizationResult(
            sanitized_object_ref="sanitized/object.pdf",
            input_sha256=str(kwargs["expected_input_sha256"]),
            output_sha256="b" * 64,
            page_count=1,
            manifest={},
        )


class _Ocr:
    async def extract(self, **kwargs: object) -> OcrResult:
        return OcrResult(
            pages=(
                OcrPage(
                    quality=PageOcrQuality(
                        page_number=1,
                        quality="normal",
                        engine="test",
                        engine_version="1",
                        preprocessing_config_version="prep-v1",
                        processing_manifest_ref="manifest://test",
                        processed_at=datetime.now(UTC),
                    ),
                    canonical_text="balance is 10",
                ),
            )
        )


class _Authority:
    def __init__(self) -> None:
        self.calls = 0

    async def persist_pages_and_plan_index(self, **kwargs: object) -> None:
        self.calls += 1


class _SanitizedStore:
    async def persist_sanitized(
        self, *, job: ClaimedProcessingJob, sanitized_object_ref: str, expected_sha256: str
    ) -> str:
        assert job.attachment_id
        assert sanitized_object_ref == "sanitized/object.pdf"
        assert expected_sha256 == "b" * 64
        return "safe/object.pdf"


def _job() -> ClaimedProcessingJob:
    now = datetime.now(UTC)
    return ClaimedProcessingJob(
        processing_job_id=uuid4(),
        tenant_id=uuid4(),
        case_id=uuid4(),
        attachment_id=uuid4(),
        source_version_id=uuid4(),
        current_stage=ProcessingStage.MALWARE_SCAN,
        lease_owner="worker",
        lease_token=uuid4(),
        lease_expires_at=now + timedelta(minutes=5),
        version=1,
    )


def _processor(input_port: _Input, authority: _Authority, scanner: _Scanner | None = None) -> CaseAttachmentProcessor:
    config = ChunkingConfig(
        tokenizer_identity="test-tokenizer-v1",
        parent_max_tokens=100,
        child_max_tokens=20,
        child_overlap_tokens=2,
        boundary_policy="paragraph",
        version="chunk-v1",
        search_projection_config_version="chunk-v1",
    )
    return CaseAttachmentProcessor(
        source=_Source(),
        input_port=input_port,
        malware_scanner=scanner or _Scanner(),
        sanitizer=_Sanitizer(),
        ocr=_Ocr(),
        parser=SafeDocumentParser(),
        chunker=ParentChildChunker(tokenizer=_Tokenizer()),
        authority=authority,
        sanitized_store=_SanitizedStore(),
        preprocessing_config_version="prep-v1",
        chunking_config=config,
        untrusted_content_config=UntrustedContentConfig(version="untrusted-v1", instruction_markers=("ignore previous",)),
    )


@pytest.mark.asyncio
async def test_processor_persists_only_after_safety_pipeline_completes() -> None:
    authority = _Authority()
    input_port = _Input(b"plain text")
    result = await _processor(input_port, authority).process(_job(), is_cancelled=lambda: _false())
    assert result is ProcessingOutcome.COMPLETED
    assert authority.calls == 1
    assert input_port.discarded


@pytest.mark.asyncio
async def test_malware_failure_is_terminal_and_never_plans_index() -> None:
    authority = _Authority()
    input_port = _Input(b"plain text")
    scanner = _Scanner(RuntimeError("scanner unavailable"))
    result = await _processor(input_port, authority, scanner).process(_job(), is_cancelled=lambda: _false())
    assert result is ProcessingOutcome.RETRYABLE_FAILURE
    assert authority.calls == 0
    assert input_port.discarded


async def _false() -> bool:
    return False
