"""Typed file-safety results; page quality is intentionally the only OCR quality granularity."""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from packages.schemas.attachment_types import ExtractionQuality


class FileKind(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    TXT = "txt"
    PNG = "png"
    JPEG = "jpeg"


class FileSignature(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: FileKind
    detected_mime_type: str


class PageOcrQuality(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_number: PositiveInt
    quality: ExtractionQuality
    score: float | None = None
    engine: str
    engine_version: str
    preprocessing_config_version: str
    processing_manifest_ref: str
    processed_at: datetime


class OcrPage(BaseModel):
    """One sanitized PDF page with its sole persisted OCR-quality record."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    quality: PageOcrQuality
    canonical_text: str = ""
    detected_language: str | None = None
    structure_locator: dict[str, object] = Field(default_factory=dict)


class SanitizationResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sanitized_object_ref: str
    input_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    output_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    page_count: PositiveInt
    manifest: dict[str, object]


class OcrResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    pages: tuple[OcrPage, ...]
