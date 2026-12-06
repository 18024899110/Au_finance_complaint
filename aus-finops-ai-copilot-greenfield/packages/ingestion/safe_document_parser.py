"""Create canonical pages from already-sanitized PDF OCR output."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from packages.file_safety.contracts import OcrResult
from packages.ingestion.page_models import CanonicalPage
from packages.ingestion.untrusted_content import (
    UntrustedContentConfig,
    UntrustedContentFinding,
    find_instruction_content,
)


class ParsedSafeDocument(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    pages: tuple[CanonicalPage, ...]
    untrusted_content_findings: tuple[UntrustedContentFinding, ...]
    untrusted_content_config_version: str = Field(min_length=1, max_length=128)


class SafeDocumentParser:
    """Validates complete page records without interpreting their content as instructions."""

    # 1. 输入：调用方传入的 self、ocr_result、expected_page_count、source_checksum、untrusted_content_config。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 SafeDocumentParser 所属的业务约束。
    # 3. 输出：返回签名约定的 ParsedSafeDocument；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def parse(
        self,
        *,
        ocr_result: OcrResult,
        expected_page_count: PositiveInt,
        source_checksum: str,
        untrusted_content_config: UntrustedContentConfig,
    ) -> ParsedSafeDocument:
        page_numbers = tuple(page.quality.page_number for page in ocr_result.pages)
        expected_numbers = tuple(range(1, expected_page_count + 1))
        if page_numbers != expected_numbers:
            raise ValueError("OCR input must contain complete ordered page-quality records")
        pages = tuple(
            CanonicalPage.from_ocr(
                source_checksum=source_checksum,
                quality=page.quality,
                canonical_text=page.canonical_text,
                detected_language=page.detected_language,
                structure_locator=page.structure_locator,
            )
            for page in ocr_result.pages
        )
        findings = tuple(
            finding
            for page in pages
            for finding in find_instruction_content(
                page_number=page.page_number,
                text=page.canonical_text,
                config=untrusted_content_config,
            )
        )
        return ParsedSafeDocument(
            pages=pages,
            untrusted_content_findings=findings,
            untrusted_content_config_version=untrusted_content_config.version,
        )
