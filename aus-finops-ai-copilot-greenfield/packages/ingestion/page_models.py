"""Canonical page records derived only from sanitized PDF OCR output."""
from __future__ import annotations

import hashlib

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from packages.file_safety.contracts import PageOcrQuality


class CanonicalPage(BaseModel):
    """Authoritative text and provenance for one sanitized PDF page."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_number: PositiveInt
    canonical_text: str
    search_text: str
    canonical_text_hash: str = Field(pattern="^[0-9a-f]{64}$")
    search_text_hash: str = Field(pattern="^[0-9a-f]{64}$")
    source_checksum: str = Field(pattern="^[0-9a-f]{64}$")
    detected_language: str | None = None
    structure_locator: dict[str, object] = Field(default_factory=dict)
    quality: PageOcrQuality

    # 1. 输入：调用方传入的 cls、source_checksum、quality、canonical_text、detected_language、structure_locator。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 CanonicalPage 所属的业务约束。
    # 3. 输出：返回签名约定的 CanonicalPage；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @classmethod
    def from_ocr(
        cls,
        *,
        source_checksum: str,
        quality: PageOcrQuality,
        canonical_text: str,
        detected_language: str | None,
        structure_locator: dict[str, object],
    ) -> CanonicalPage:
        return cls(
            page_number=quality.page_number,
            canonical_text=canonical_text,
            search_text=canonical_text,
            canonical_text_hash=_hash(canonical_text),
            search_text_hash=_hash(canonical_text),
            source_checksum=source_checksum,
            detected_language=detected_language,
            structure_locator=structure_locator,
            quality=quality,
        )


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
