"""Build an evaluation-only OCR Gold Set with page-aligned independent text truth."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SOURCE_DATASET = ROOT / "artifacts/goldset/document_ocr/v4"
RAW_PDF = ROOT / "artifacts/goldset/raw_sources/v1/oaic-app-guidelines-chapter-3.pdf"
RAW_MANIFEST = ROOT / "artifacts/goldset/raw_sources/v1/manifest.json"
PROTOCOL_HASH = "1572f45e9180ddec3d85455916dfee0b57471cd01f85f160fd7c70e9617a0c3e"
DEFAULT_OUTPUT = ROOT / "artifacts/goldset/document_ocr/v5"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _native_pages() -> list[str]:
    with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as output:
        text_path = Path(output.name)
    try:
        executable = shutil.which("pdftotext") or r"C:\Program Files\Git\mingw64\bin\pdftotext.exe"
        subprocess.run(
            [executable, "-f", "1", "-l", "3", "-layout", str(RAW_PDF), str(text_path)],
            check=True,
            capture_output=True,
        )
        pages = [part.replace("\r\n", "\n").strip() for part in text_path.read_bytes().decode("cp1252").split("\f")]
    finally:
        text_path.unlink(missing_ok=True)
    if len(pages) < 3:
        raise RuntimeError("native PDF text did not contain three pages")
    # The cover's agency mark is an image and is absent from the PDF text layer.
    pages[0] = (
        "Australian Government\n\n"
        "Office of the Australian Information Commissioner\n\n"
        "Australian Privacy Principles Guidelines\n"
        "Privacy Act 1988\n\n"
        "Combined May 2026\n\n"
        "OAIC"
    )
    return pages[:3]


def build(output: Path) -> Path:
    source_pages = [
        json.loads(line)
        for line in (SOURCE_DATASET / "pages.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    native = _native_pages()
    for page in source_pages:
        if page.get("document_id") == "oaic-app-guidelines-sample" and int(page["page_number"]) <= 3:
            page["canonical_text"] = native[int(page["page_number"]) - 1]
            page["coverage_tags"] = ["native_text", "images"] if page["page_number"] == 1 else ["native_text"]
            page["governance_ref"] = "https://www.oaic.gov.au/__data/assets/pdf_file/0032/263777/12-May-Consolidated-APP-Guidelines-Updated-Chapter-3.pdf#pages=1-3"
    pages_bytes = "".join(json.dumps(page, ensure_ascii=False, separators=(",", ":")) + "\n" for page in source_pages).encode("utf-8")
    output.mkdir(parents=True, exist_ok=True)
    (output / "pages.jsonl").write_bytes(pages_bytes)
    raw_manifest = json.loads(RAW_MANIFEST.read_text(encoding="utf-8"))
    dataset_base: dict[str, Any] = {
        "dataset_id": "document-ocr-v5-page-aligned-public-and-synthetic",
        "version": "v5",
        "governance_basis": "downloaded rights-cleared OAIC public PDF native text layer plus synthetic OCR safety fixtures; evaluation-only",
        "pages_file": "pages.jsonl",
        "pages_sha256": _sha256(pages_bytes),
        "experiment_protocol_sha256": PROTOCOL_HASH,
    }
    _write_json(
        output / "manifest.json",
        {
            **dataset_base,
            "raw_source_manifest_sha256": raw_manifest["manifest_sha256"],
            "dataset_sha256": _sha256(json.dumps(dataset_base, sort_keys=True, separators=(",", ":")).encode()),
        },
    )
    _write_json(
        output / "sources.json",
        {
            "raw_source_manifest": "../../raw_sources/v1/manifest.json",
            "raw_source_manifest_sha256": raw_manifest["manifest_sha256"],
            "official_pdf_source_id": "oaic-app-guidelines-chapter-3",
            "truth_method": "independent native PDF text extraction for pages 2-3; manually verified cover text for page 1 image mark",
            "synthetic_fixtures": ["synthetic-capacity-v3", "synthetic-business-uat-v3", "synthetic-hard-safety-v3", "synthetic-holdout-v3"],
            "rights_review_status": "candidate_for_manual_review",
            "production_knowledge_approval": False,
        },
    )
    (output / "README.md").write_text(
        "# Document/OCR Gold Set v5（页级真值对齐）\n\n"
        "OAIC 前三页使用与真实 OCR 相同页范围的独立 PDF 文本真值；封面图形中的机构标识由人工核验补全。"
        "其余合成页面沿用 v4。每页只保留页级质量标签和可选诊断分数，不保存逐词或逐块 confidence。\n\n"
        "本版本仅用于 Plan 03 evaluation-only 评测，不能激活运行时 OCR 参数。\n",
        encoding="utf-8",
    )
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    print(build(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
