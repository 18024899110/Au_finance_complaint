import pytest

from packages.file_safety.signature import detect_signature, require_supported_signature


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"%PDF-1.7\n", "pdf"),
        (b"PK\x03\x04" + b"word/document.xml", "docx"),
        (b"\x89PNG\r\n\x1a\n", "png"),
        (b"\xff\xd8\xff\xe0", "jpeg"),
        (b"plain text\n", "txt"),
    ],
)
def test_detects_supported_content_signatures(content: bytes, expected: str) -> None:
    assert detect_signature(content).kind.value == expected


def test_rejects_legacy_binary_document_and_declared_mismatch() -> None:
    with pytest.raises(ValueError, match="legacy binary"):
        require_supported_signature(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "application/msword")
    with pytest.raises(ValueError, match="does not match"):
        require_supported_signature(b"%PDF-1.7\n", "image/png")
