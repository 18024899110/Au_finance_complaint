"""Build a locator-bound, evaluation-only Retrieval source-window bundle."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
V6 = ROOT / "artifacts/goldset/retrieval/v6"
RAW = ROOT / "artifacts/goldset/raw_sources/v1"
OUT = ROOT / "artifacts/goldset/retrieval/v7"


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _raw_source(source_id: str) -> dict[str, Any]:
    manifest = json.loads((RAW / "manifest.json").read_text(encoding="utf-8"))
    for source in manifest["sources"]:
        if source["source_id"] == source_id:
            return source
    raise ValueError(f"unknown raw source: {source_id}")


def _canonical_hash(text: str) -> str:
    return _sha256(text.encode("utf-8"))


def build() -> Path:
    records = [
        json.loads(line)
        for line in (V6 / "corpus.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rows: list[dict[str, Any]] = []
    legal_fragments = {
        "public-v4-corp-s912a": ("corporations-act-2001-latest", "s912A"),
        "public-v4-corp-s912a-records": ("corporations-act-2001-latest", "s912A"),
        "public-v4-privacy-app6": ("privacy-act-1988-latest", "sch1-cl6"),
        "public-v4-privacy-app11": ("privacy-act-1988-latest", "sch1-cl11"),
        "public-v4-oaic-web-guideline-scope": ("oaic-app-guidelines-web", "guidelines"),
    }
    for record in records:
        entity_id = record["entity_id"]
        text = record["canonical_text"]
        if entity_id in legal_fragments:
            raw_source_id, fragment = legal_fragments[entity_id]
            locator_type = "legal_fragment"
            locator: dict[str, Any] = {"fragment": fragment, "anchor_text_sha256": _canonical_hash(text)}
        elif entity_id == "public-v4-oaic-guideline-status":
            raw_source_id = "oaic-app-guidelines-chapter-3"
            pdf_text = (ROOT / "artifacts/goldset/document_ocr/oaic-text.txt").read_text(encoding="utf-8")
            start = pdf_text.index("The APP guidelines are not legally binding")
            end = start + len("The APP guidelines are not legally binding and do not constitute legal advice.")
            locator_type = "pdf_page_span"
            locator = {
                "page_number": 2,
                "char_start": start,
                "char_end": end,
                "anchor_text_sha256": _canonical_hash(text),
            }
        else:
            raw_source_id = "synthetic-evaluation-fixture"
            locator_type = "synthetic_inline"
            locator = {"fixture_id": entity_id, "anchor_text_sha256": _canonical_hash(text)}
        rows.append(
            {
                "example_id": entity_id.removeprefix("public-v4-"),
                "raw_source_id": raw_source_id,
                "source_id": record["source_id"],
                "source_version_id": record["source_version_id"],
                "tenant_id": record.get("tenant_id"),
                "case_id": record.get("case_id"),
                "coverage_labels": sorted(record.get("coverage_labels", [])),
                "source_file": (
                    f"artifacts/goldset/raw_sources/v1/{_raw_source(raw_source_id)['path']}"
                    if raw_source_id != "synthetic-evaluation-fixture"
                    else "artifacts/goldset/retrieval/v6/corpus.jsonl"
                ),
                "source_file_sha256": (
                    _raw_source(raw_source_id)["sha256"]
                    if raw_source_id != "synthetic-evaluation-fixture"
                    else _canonical_hash(text)
                ),
                "locator_type": locator_type,
                "locator": locator,
                "canonical_text": text,
                "search_text": record["search_text"],
                "canonical_text_sha256": _canonical_hash(text),
            }
        )
    OUT.mkdir(parents=True, exist_ok=True)
    rows_bytes = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows).encode("utf-8")
    (OUT / "source-windows.jsonl").write_bytes(rows_bytes)
    base = {
        "bundle_id": "retrieval-source-windows-v7",
        "version": "v7",
        "source_windows_file": "source-windows.jsonl",
        "source_windows_sha256": _sha256(rows_bytes),
        "raw_source_manifest": "../../raw_sources/v1/manifest.json",
        "raw_source_manifest_sha256": json.loads((RAW / "manifest.json").read_text(encoding="utf-8"))["manifest_sha256"],
        "derived_from_corpus": "../v6/corpus-manifest.json",
        "evaluation_only": True,
    }
    manifest_hash = _sha256(json.dumps(base, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    (OUT / "manifest.json").write_text(json.dumps({**base, "manifest_sha256": manifest_hash}, indent=2) + "\n", encoding="utf-8")
    (OUT / "README.md").write_text(
        "# Retrieval source windows v7\n\n"
        "每条评测答案绑定原始 source hash 与稳定 locator：法规/网页使用 URL fragment，OAIC PDF 使用页码和字符范围，合成样例使用 fixture locator。\n\n"
        "该 bundle 仅用于对每个 Plan 01 候选重新切片和建立隔离评测 Collection；不进入业务 PostgreSQL，不切换正式 Alias，也不能单独批准运行时参数。\n",
        encoding="utf-8",
    )
    return OUT


if __name__ == "__main__":
    print(build())
