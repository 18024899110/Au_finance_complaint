from __future__ import annotations

import hashlib

import pytest

from packages.file_safety.clamav_client import ClamAvClient, ClamAvThreatDetected, ClamAvUnavailable
from packages.file_safety.contracts import FileKind
from packages.file_safety.ocr_client import OcrClient, OcrUnavailable
from packages.file_safety.sanitizer_client import SanitizerClient, SanitizerUnavailable


@pytest.mark.asyncio
async def test_clamav_unavailable_is_never_treated_as_clean() -> None:
    client = ClamAvClient(host="127.0.0.1", port=1, timeout_seconds=0.01)
    with pytest.raises(ClamAvUnavailable):
        await client.scan_bytes(b"test")


@pytest.mark.asyncio
async def test_clamav_finding_is_a_terminal_threat() -> None:
    reader = _Reader(b"stream: Eicar-Test-Signature FOUND\x00")
    client = ClamAvClient(host="unused", port=3310, timeout_seconds=1, connector=lambda: (reader, _Writer()))
    with pytest.raises(ClamAvThreatDetected):
        await client.scan_bytes(b"test")


@pytest.mark.asyncio
async def test_sanitizer_and_ocr_dependency_failures_are_explicit() -> None:
    sanitizer = SanitizerClient(base_url="http://127.0.0.1:1", timeout_seconds=0.01)
    with pytest.raises(SanitizerUnavailable):
        await sanitizer.sanitize(
            input_object_ref="inbox/input.pdf",
            expected_input_sha256=hashlib.sha256(b"input").hexdigest(),
            detected_kind=FileKind.PDF,
            preprocessing_config_version="unapproved",
        )
    ocr = OcrClient(base_url="http://127.0.0.1:1", timeout_seconds=0.01)
    with pytest.raises(OcrUnavailable):
        await ocr.extract(
            sanitized_object_ref="outbox/output.pdf",
            expected_pdf_sha256=hashlib.sha256(b"pdf").hexdigest(),
            expected_page_count=1,
            preprocessing_config_version="unapproved",
        )


@pytest.mark.asyncio
async def test_ocr_rejects_non_page_level_confidence(monkeypatch: pytest.MonkeyPatch) -> None:
    def response(*_: object) -> bytes:
        return b'''{"pages":[{"page_number":1,"quality":"normal","score":99.0,"engine":"tesseract","engine_version":"5","preprocessing_config_version":"test","processing_manifest_ref":"manifest://test","processed_at":"2026-08-16T00:00:00Z","word_confidence":99.0}]}'''

    monkeypatch.setattr("packages.file_safety.ocr_client._read_response", response)
    client = OcrClient(base_url="http://unused", timeout_seconds=1)

    with pytest.raises(OcrUnavailable):
        await client.extract(
            sanitized_object_ref="sanitized/example.pdf",
            expected_pdf_sha256=hashlib.sha256(b"pdf").hexdigest(),
            expected_page_count=1,
            preprocessing_config_version="test",
        )


@pytest.mark.asyncio
async def test_ocr_accepts_text_and_locators_without_persisted_confidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def response(*_: object) -> bytes:
        return (
            b'{"pages":[{"page_number":1,"quality":"normal","score":99.0,'
            b'"engine":"tesseract","engine_version":"5",'
            b'"preprocessing_config_version":"test","processing_manifest_ref":"manifest://test",'
            b'"processed_at":"2026-08-16T00:00:00Z","canonical_text":"Balance $100",'
            b'"detected_language":"en","structure_locator":{"paragraphs":[{"locator":"p:1"}]}}]}'
        )

    monkeypatch.setattr("packages.file_safety.ocr_client._read_response", response)
    result = await OcrClient(base_url="http://unused", timeout_seconds=1).extract(
        sanitized_object_ref="sanitized/example.pdf",
        expected_pdf_sha256=hashlib.sha256(b"pdf").hexdigest(),
        expected_page_count=1,
        preprocessing_config_version="test",
    )

    assert result.pages[0].canonical_text == "Balance $100"
    assert result.pages[0].structure_locator == {"paragraphs": [{"locator": "p:1"}]}


class _Reader:
    def __init__(self, value: bytes) -> None:
        self._value = value

    async def readuntil(self, separator: bytes) -> bytes:
        return self._value


class _Writer:
    def write(self, data: bytes) -> None:
        return None

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        return None

    async def wait_closed(self) -> None:
        return None
