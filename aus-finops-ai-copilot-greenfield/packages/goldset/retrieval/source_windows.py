"""Validated source-window truth for candidate-specific retrieval chunking."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SourceWindow(BaseModel):
    """A bounded excerpt tied to an immutable raw source locator."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    example_id: str = Field(min_length=1)
    raw_source_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    source_version_id: str = Field(min_length=1)
    tenant_id: str | None = None
    case_id: str | None = None
    coverage_labels: tuple[str, ...] = ()
    source_file: str = Field(min_length=1)
    source_file_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    locator_type: Literal["legal_fragment", "pdf_page_span", "synthetic_inline"]
    locator: dict[str, Any] = Field(min_length=1)
    canonical_text: str = Field(min_length=1)
    search_text: str = Field(min_length=1)
    canonical_text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    context_text: str | None = None
    context_text_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @property
    def chunking_text(self) -> str:
        """Use reviewed surrounding source context when available."""
        return self.context_text or self.canonical_text


@dataclass(frozen=True, slots=True)
class SourceWindowBundle:
    version: str
    manifest_hash: str
    source_windows: tuple[SourceWindow, ...]


class SourceWindowValidationError(ValueError):
    """The source-window bundle is malformed or not content addressed."""


def load_source_windows(manifest_path: Path) -> SourceWindowBundle:
    manifest = _load_json(manifest_path)
    rows_path = manifest_path.parent / _required(manifest, "source_windows_file")
    rows_bytes = rows_path.read_bytes()
    rows_hash = _sha256(rows_bytes)
    if rows_hash != _required_hash(manifest, "source_windows_sha256"):
        raise SourceWindowValidationError("source windows hash does not match manifest")
    try:
        windows = tuple(
            SourceWindow.model_validate_json(line)
            for line in rows_bytes.decode("utf-8").splitlines()
            if line.strip()
        )
    except (UnicodeDecodeError, ValueError) as error:
        raise SourceWindowValidationError("invalid source-window JSONL") from error
    if not windows:
        raise SourceWindowValidationError("source-window bundle must not be empty")
    if len({window.example_id for window in windows}) != len(windows):
        raise SourceWindowValidationError("source-window example IDs must be unique")
    for window in windows:
        if _sha256(window.canonical_text.encode("utf-8")) != window.canonical_text_sha256:
            raise SourceWindowValidationError(f"canonical text hash mismatch: {window.example_id}")
        if window.context_text is not None:
            if window.context_text_sha256 is None:
                raise SourceWindowValidationError(f"context text hash missing: {window.example_id}")
            if _sha256(window.context_text.encode("utf-8")) != window.context_text_sha256:
                raise SourceWindowValidationError(f"context text hash mismatch: {window.example_id}")
        if window.locator_type == "legal_fragment" and not window.locator.get("fragment"):
            raise SourceWindowValidationError(f"legal fragment locator missing: {window.example_id}")
        if window.locator_type == "pdf_page_span":
            if not isinstance(window.locator.get("page_number"), int):
                raise SourceWindowValidationError(f"PDF page locator missing: {window.example_id}")
            if not isinstance(window.locator.get("char_start"), int) or not isinstance(
                window.locator.get("char_end"), int
            ):
                raise SourceWindowValidationError(f"PDF character span missing: {window.example_id}")
    return SourceWindowBundle(
        version=_required(manifest, "version"),
        manifest_hash=_required_hash(manifest, "manifest_sha256"),
        source_windows=windows,
    )


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SourceWindowValidationError(f"cannot read manifest: {path}") from error
    if not isinstance(value, dict):
        raise SourceWindowValidationError("manifest must be an object")
    return value


def _required(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SourceWindowValidationError(f"manifest field {key} is required")
    return value


def _required_hash(payload: dict[str, Any], key: str) -> str:
    value = _required(payload, key)
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise SourceWindowValidationError(f"manifest field {key} must be SHA-256")
    return value


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()
