"""The renderer fixture is deterministic and has no dependency on an office package."""

from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile

from scripts.rendering.create_docx_fixture import write_fixture


def test_docx_fixture_contains_only_expected_safe_parts(tmp_path: Path) -> None:
    first = tmp_path / "first.docx"
    second = tmp_path / "second.docx"
    write_fixture(first)
    write_fixture(second)

    assert first.read_bytes() == second.read_bytes()
    with ZipFile(first) as package:
        assert set(package.namelist()) == {
            "[Content_Types].xml",
            "_rels/.rels",
            "word/document.xml",
            "docProps/core.xml",
        }
        document = package.read("word/document.xml").decode("utf-8")
        assert "Canonical text for DOCX to PDF conversion." in document
        assert "w:hyperlink" not in document
        relationships = package.read("_rels/.rels").decode("utf-8")
        assert "TargetMode=\"External\"" not in relationships
