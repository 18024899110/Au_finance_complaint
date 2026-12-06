"""Controlled reader boundary for already-sanitized Case documents."""
from __future__ import annotations

from typing import Protocol


class SafeDocumentReaderUnavailable(RuntimeError):
    code = "safe_document_reader_not_configured"


class SafeDocumentReader(Protocol):
    async def read_sanitized(self, *, sanitized_storage_ref: str) -> bytes: ...


class UnavailableSafeDocumentReader(SafeDocumentReader):
    async def read_sanitized(self, *, sanitized_storage_ref: str) -> bytes:
        del sanitized_storage_ref
        raise SafeDocumentReaderUnavailable(SafeDocumentReaderUnavailable.code)
