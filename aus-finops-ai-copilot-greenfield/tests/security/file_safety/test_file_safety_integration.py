"""Opt-in verification against the internal-only Docker file-safety profile."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import zipfile
import zlib
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.file_safety_integration


def _run(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(arguments, check=True, capture_output=True, text=True)


def _png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return len(payload).to_bytes(4, "big") + kind + payload + zlib.crc32(kind + payload).to_bytes(4, "big")

    header = width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x02\x00\x00\x00"
    pixels = b"".join(b"\x00" + b"\x20\x40\x60" * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


def _sanitizer_id() -> str:
    container_id = _run("docker", "compose", "--profile", "file-safety", "ps", "-q", "document-sanitizer")
    if not container_id.stdout.strip():
        pytest.skip("document-sanitizer is not running")
    return container_id.stdout.strip()


def _post_inside(container_id: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
    script = """
import json
import sys
from urllib.request import Request, urlopen

payload = sys.argv[2].encode("utf-8")
request = Request(sys.argv[1], data=payload, headers={"Content-Type": "application/json"}, method="POST")
with urlopen(request, timeout=30) as response:
    print(response.read().decode("utf-8"))
"""
    completed = _run(
        "docker",
        "exec",
        container_id,
        "python",
        "-c",
        script,
        f"http://127.0.0.1:8080{path}",
        json.dumps(payload),
    )
    return json.loads(completed.stdout)


def _post_inside_rejection(container_id: str, path: str, payload: dict[str, Any]) -> str:
    script = """
import json
import sys
from urllib.request import Request, urlopen

payload = sys.argv[2].encode("utf-8")
request = Request(sys.argv[1], data=payload, headers={"Content-Type": "application/json"}, method="POST")
urlopen(request, timeout=30)
"""
    completed = subprocess.run(
        [
            "docker",
            "exec",
            container_id,
            "python",
            "-c",
            script,
            f"http://127.0.0.1:8080{path}",
            json.dumps(payload),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
    return completed.stderr


@pytest.mark.skipif(not os.getenv("FILE_SAFETY_INTEGRATION"), reason="requires isolated Docker profile")
def test_sanitizer_reconstructs_pdf_and_ocr_emits_only_page_quality(tmp_path: Path) -> None:
    container_id = _sanitizer_id()
    source = tmp_path / "fixture.txt"
    source.write_text("Account complaint reference 12345\n", encoding="utf-8")
    _run("docker", "cp", str(source), f"{container_id}:/work/inbox/fixture.txt")

    source_bytes = source.read_bytes()
    sanitized = _post_inside(
        container_id,
        "/sanitize",
        {
            "input_object_ref": "fixture.txt",
            "expected_input_sha256": hashlib.sha256(source_bytes).hexdigest(),
            "detected_kind": "txt",
            "preprocessing_config_version": "test-fixture-unapproved",
        },
    )

    assert sanitized["page_count"] == 1
    assert sanitized["sanitized_object_ref"].startswith("sanitized/")
    assert sanitized["manifest"]["rasterized"] is True
    assert _run(
        "docker",
        "exec",
        container_id,
        "test",
        "-s",
        f"/work/outbox/{sanitized['sanitized_object_ref']}",
    ).returncode == 0

    ocr = _post_inside(
        container_id,
        "/ocr",
        {
            "sanitized_object_ref": sanitized["sanitized_object_ref"],
            "expected_pdf_sha256": sanitized["output_sha256"],
            "expected_page_count": sanitized["page_count"],
            "preprocessing_config_version": "test-fixture-unapproved",
        },
    )

    page = ocr["pages"][0]
    assert [page["page_number"] for page in ocr["pages"]] == [1]
    assert page["quality"] == "low_confidence_ocr"
    assert page["engine"] == "tesseract"
    assert page["preprocessing_config_version"] == "test-fixture-unapproved"
    assert {"word_confidence", "block_confidence", "cell_confidence"}.isdisjoint(page)


@pytest.mark.skipif(not os.getenv("FILE_SAFETY_INTEGRATION"), reason="requires isolated Docker profile")
@pytest.mark.parametrize(
    ("filename", "content", "kind"),
    [
        (
            "image.png",
            _png(10, 10),
            "png",
        ),
    ],
)
def test_sanitizer_reconstructs_supported_image(
    tmp_path: Path, filename: str, content: bytes, kind: str
) -> None:
    container_id = _sanitizer_id()
    source = tmp_path / filename
    source.write_bytes(content)
    _run("docker", "cp", str(source), f"{container_id}:/work/inbox/{filename}")

    result = _post_inside(
        container_id,
        "/sanitize",
        {
            "input_object_ref": filename,
            "expected_input_sha256": hashlib.sha256(content).hexdigest(),
            "detected_kind": kind,
            "preprocessing_config_version": "test-fixture-unapproved",
        },
    )

    assert result["page_count"] == 1
    assert result["sanitized_object_ref"].endswith(".pdf")


@pytest.mark.skipif(not os.getenv("FILE_SAFETY_INTEGRATION"), reason="requires isolated Docker profile")
def test_sanitizer_reconstructs_standard_docx(tmp_path: Path) -> None:
    container_id = _sanitizer_id()
    text = tmp_path / "fixture.txt"
    text.write_text("Complaint document\n", encoding="utf-8")
    _run("docker", "cp", str(text), f"{container_id}:/work/inbox/fixture.txt")
    _run(
        "docker",
        "exec",
        container_id,
        "libreoffice",
        "--headless",
        "--convert-to",
        "docx",
        "--outdir",
        "/work/inbox",
        "/work/inbox/fixture.txt",
    )
    checksum = _run("docker", "exec", container_id, "sha256sum", "/work/inbox/fixture.docx").stdout.split()[0]

    result = _post_inside(
        container_id,
        "/sanitize",
        {
            "input_object_ref": "fixture.docx",
            "expected_input_sha256": checksum,
            "detected_kind": "docx",
            "preprocessing_config_version": "test-fixture-unapproved",
        },
    )

    assert result["page_count"] == 1
    assert result["manifest"]["input_kind"] == "docx"


@pytest.mark.skipif(not os.getenv("FILE_SAFETY_INTEGRATION"), reason="requires isolated Docker profile")
@pytest.mark.parametrize(
    ("filename", "content", "kind"),
    [
        ("encrypted.pdf", b"%PDF-1.7\n/Encrypt", "pdf"),
        ("macro.docx", None, "docx"),
        ("embedded.docx", None, "docx"),
    ],
)
def test_sanitizer_hard_rejects_deterministic_active_content(
    tmp_path: Path, filename: str, content: bytes | None, kind: str
) -> None:
    if content is None:
        document = tmp_path / filename
        member = "word/vbaProject.bin" if filename == "macro.docx" else "word/embeddings/object.bin"
        with zipfile.ZipFile(document, "w") as archive:
            archive.writestr("word/document.xml", "<document />")
            archive.writestr(member, b"active")
        content = document.read_bytes()
    else:
        document = tmp_path / filename
        document.write_bytes(content)

    container_id = _sanitizer_id()
    _run("docker", "cp", str(document), f"{container_id}:/work/inbox/{filename}")
    stderr = _post_inside_rejection(
        container_id,
        "/sanitize",
        {
            "input_object_ref": filename,
            "expected_input_sha256": hashlib.sha256(content).hexdigest(),
            "detected_kind": kind,
            "preprocessing_config_version": "test-fixture-unapproved",
        },
    )

    assert "HTTP Error 422" in stderr


@pytest.mark.skipif(not os.getenv("FILE_SAFETY_INTEGRATION"), reason="requires isolated Docker profile")
def test_sanitizer_container_has_only_the_internal_network_and_no_published_port() -> None:
    container_id = _sanitizer_id()
    format_string = "{{json .HostConfig.CapDrop}}|{{json .HostConfig.ReadonlyRootfs}}|{{json .HostConfig.SecurityOpt}}|{{json .NetworkSettings.Networks}}|{{json .NetworkSettings.Ports}}"
    fields = _run("docker", "inspect", "--format", format_string, container_id).stdout.strip().split("|")
    cap_drop, read_only_root, security_opt, networks, ports = (json.loads(field) for field in fields)

    assert cap_drop == ["ALL"]
    assert read_only_root is True
    assert security_opt == ["no-new-privileges:true"]
    assert list(networks) == ["aus-finops-ai-copilot-greenfield_document-processing"]
    assert ports == {"8080/tcp": None}
