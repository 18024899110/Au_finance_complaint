"""Isolated document disarm/reconstruction and page-level OCR service."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

WORK_ROOT = Path("/work")
INPUT_ROOT = WORK_ROOT / "inbox"
OUTPUT_ROOT = WORK_ROOT / "outbox"
MAX_INPUT_BYTES = 20_000_000
MAX_OUTPUT_BYTES = 100_000_000


class _SanitizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_object_ref: Annotated[str, Field(min_length=1, max_length=512)]
    expected_input_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    detected_kind: Literal["pdf", "docx", "txt", "png", "jpeg"]
    preprocessing_config_version: Annotated[str, Field(min_length=1, max_length=128)]


class _OcrRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sanitized_object_ref: Annotated[str, Field(min_length=1, max_length=512)]
    expected_pdf_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    expected_page_count: Annotated[int, Field(gt=0, le=300)]
    preprocessing_config_version: Annotated[str, Field(min_length=1, max_length=128)]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/sanitize")
def sanitize(request: _SanitizeRequest) -> dict[str, object]:
    source = _resolve_reference(INPUT_ROOT, request.input_object_ref)
    content = _read_input(source)
    input_sha256 = _sha256(content)
    if input_sha256 != request.expected_input_sha256:
        raise HTTPException(status_code=422, detail="input checksum mismatch")

    findings = _inspect_input(source, content, request.detected_kind)
    if any(finding["severity"] == "hard_reject" for finding in findings):
        raise HTTPException(status_code=422, detail={"code": "deterministic_threat", "findings": findings})

    work_dir = WORK_ROOT / "jobs" / str(uuid.uuid4())
    work_dir.mkdir(parents=True, mode=0o700)
    try:
        source_pdf = _to_pdf(source, request.detected_kind, work_dir)
        pages = _rasterize_pdf(source_pdf, work_dir)
        output_ref = f"sanitized/{uuid.uuid4()}.pdf"
        output_path = _resolve_reference(OUTPUT_ROOT, output_ref)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        _build_pdf(pages, output_path)
        output = _read_file(output_path, MAX_OUTPUT_BYTES)
        if not output.startswith(b"%PDF-"):
            raise RuntimeError("reconstruction did not create a PDF")
        return {
            "sanitized_object_ref": output_ref,
            "input_sha256": input_sha256,
            "output_sha256": _sha256(output),
            "page_count": len(pages),
            "manifest": {
                "manifest_version": "document-sanitizer-v1",
                "processed_at": datetime.now(UTC).isoformat(),
                "input_kind": request.detected_kind,
                "preprocessing_config_version": request.preprocessing_config_version,
                "findings": findings,
                "tools": _tool_versions(),
                "rasterized": True,
            },
        }
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(status_code=422, detail="sanitization failed") from error
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@app.post("/ocr")
def ocr(request: _OcrRequest) -> dict[str, object]:
    source = _resolve_reference(OUTPUT_ROOT, request.sanitized_object_ref)
    content = _read_file(source, MAX_OUTPUT_BYTES)
    if _sha256(content) != request.expected_pdf_sha256 or not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=422, detail="sanitized PDF checksum mismatch")

    work_dir = WORK_ROOT / "jobs" / str(uuid.uuid4())
    work_dir.mkdir(parents=True, mode=0o700)
    try:
        pages = _rasterize_pdf(source, work_dir)
        if len(pages) != request.expected_page_count:
            raise HTTPException(status_code=422, detail="sanitized PDF page count mismatch")
        processed_at = datetime.now(UTC).isoformat()
        engine_version = _command_version("tesseract", "--version")
        return {
            "pages": [
                _ocr_page(
                    page_number=page_number,
                    page=page,
                    engine_version=engine_version,
                    preprocessing_config_version=request.preprocessing_config_version,
                    manifest_ref=_manifest_ref(content, request.preprocessing_config_version),
                    processed_at=processed_at,
                )
                for page_number, page in enumerate(pages, start=1)
            ]
        }
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(status_code=422, detail="OCR failed") from error
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _resolve_reference(root: Path, reference: str) -> Path:
    candidate = (root / reference).resolve()
    if root not in candidate.parents or candidate.is_symlink():
        raise HTTPException(status_code=422, detail="object reference is outside its allowed root")
    return candidate


def _read_input(path: Path) -> bytes:
    return _read_file(path, MAX_INPUT_BYTES)


def _read_file(path: Path, max_bytes: int) -> bytes:
    if not path.is_file() or path.is_symlink():
        raise HTTPException(status_code=422, detail="object reference is not a regular file")
    size = path.stat().st_size
    if size <= 0 or size > max_bytes:
        raise HTTPException(status_code=422, detail="input size is unsupported")
    return path.read_bytes()


def _inspect_input(path: Path, content: bytes, kind: str) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    if kind == "pdf":
        if b"/Encrypt" in content:
            findings.append({"type": "password_protected", "severity": "hard_reject"})
        if b"/JavaScript" in content or b"/JS" in content:
            findings.append({"type": "active_content", "severity": "hard_reject"})
        if b"/EmbeddedFile" in content:
            findings.append({"type": "embedded_object", "severity": "hard_reject"})
        if b"/URI" in content:
            findings.append({"type": "external_link", "severity": "removed_by_reconstruction"})
    if kind == "docx":
        try:
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
                external_link = any(
                    name.endswith(".rels") and b"TargetMode=\"External\"" in archive.read(name)
                    for name in names
                )
        except zipfile.BadZipFile as error:
            raise HTTPException(status_code=422, detail="invalid DOCX package") from error
        if any(name.lower().endswith("vbaproject.bin") for name in names):
            findings.append({"type": "macro", "severity": "hard_reject"})
        if any(name.startswith("word/embeddings/") for name in names):
            findings.append({"type": "embedded_object", "severity": "hard_reject"})
        if external_link:
            findings.append({"type": "external_link", "severity": "removed_by_reconstruction"})
    return findings


def _to_pdf(source: Path, kind: str, work_dir: Path) -> Path:
    if kind == "pdf":
        return source
    if kind in {"docx", "txt"}:
        completed = _run(
            [
                "libreoffice",
                "--headless",
                "--safe-mode",
                "--convert-to",
                "pdf",
                "--outdir",
                str(work_dir),
                str(source),
            ],
            timeout=30,
        )
        produced = work_dir / f"{source.stem}.pdf"
        if completed.returncode != 0 or not produced.is_file():
            raise RuntimeError("LibreOffice conversion failed")
        return produced
    if kind in {"png", "jpeg"}:
        produced = work_dir / "image.pdf"
        completed = _run(["img2pdf", "--output", str(produced), str(source)], timeout=30)
        if completed.returncode != 0 or not produced.is_file():
            raise RuntimeError("image conversion failed")
        return produced
    raise RuntimeError("unsupported input type")


def _rasterize_pdf(pdf: Path, work_dir: Path) -> list[Path]:
    prefix = work_dir / "page"
    completed = _run(["pdftoppm", "-png", str(pdf), str(prefix)], timeout=60)
    pages = sorted(work_dir.glob("page-*.png"))
    if completed.returncode != 0 or not pages:
        raise RuntimeError("PDF rasterization failed")
    return pages


def _build_pdf(pages: list[Path], output: Path) -> None:
    completed = _run(["img2pdf", "--output", str(output), *(str(page) for page in pages)], timeout=60)
    if completed.returncode != 0:
        raise RuntimeError("PDF reconstruction failed")


def _diagnostic_score(page: Path) -> float | None:
    completed = _run(["tesseract", str(page), "stdout", "tsv"], timeout=30)
    if completed.returncode != 0:
        return None
    confidences = [
        float(value)
        for line in completed.stdout.splitlines()[1:]
        if len(fields := line.split("\t")) > 10 and (value := fields[10]) not in {"", "-1"}
    ]
    return sum(confidences) / len(confidences) if confidences else None


def _page_text(page: Path) -> str:
    completed = _run(["tesseract", str(page), "stdout"], timeout=30)
    if completed.returncode != 0:
        raise RuntimeError("text extraction failed")
    return completed.stdout


def _ocr_page(
    *,
    page_number: int,
    page: Path,
    engine_version: str,
    preprocessing_config_version: str,
    manifest_ref: str,
    processed_at: str,
) -> dict[str, object]:
    text = _page_text(page)
    return {
        "page_number": page_number,
        "quality": "low_confidence_ocr",
        "score": _diagnostic_score(page),
        "engine": "tesseract",
        "engine_version": engine_version,
        "preprocessing_config_version": preprocessing_config_version,
        "processing_manifest_ref": manifest_ref,
        "processed_at": processed_at,
        "canonical_text": text,
        "detected_language": "und",
        "structure_locator": _page_structure_locator(page_number, text),
    }


def _page_structure_locator(page_number: int, text: str) -> dict[str, list[dict[str, str]]]:
    paragraphs = [{"locator": f"page:{page_number}:paragraph:1"}] if text.strip() else []
    return {"titles": [], "paragraphs": paragraphs, "tables": [], "cells": []}


def _manifest_ref(content: bytes, config_version: str) -> str:
    return f"manifest://ocr/{config_version}/{_sha256(content)}"


def _tool_versions() -> dict[str, str]:
    return {
        "libreoffice": _command_version("libreoffice", "--version"),
        "poppler": _command_version("pdftoppm", "-v"),
        "tesseract": _command_version("tesseract", "--version"),
    }


def _command_version(command: str, argument: str) -> str:
    completed = _run([command, argument], timeout=10)
    output = completed.stdout or completed.stderr
    return output.splitlines()[0][:128] if completed.returncode == 0 and output else "unknown"


def _run(command: list[str], *, timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, check=False, capture_output=True, text=True, timeout=timeout)


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()
