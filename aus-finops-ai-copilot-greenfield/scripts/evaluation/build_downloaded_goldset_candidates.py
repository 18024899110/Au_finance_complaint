"""Build evaluation-only Gold Set candidates bound to downloaded raw sources."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL_HASH = "1572f45e9180ddec3d85455916dfee0b57471cd01f85f160fd7c70e9617a0c3e"
RAW_MANIFEST = ROOT / "artifacts/goldset/raw_sources/v1/manifest.json"


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def raw_manifest_hash() -> str:
    payload = json.loads(RAW_MANIFEST.read_text(encoding="utf-8"))
    return payload["manifest_sha256"]


def raw_source_id_for_url(url: str) -> str | None:
    mapping = {
        "https://www.legislation.gov.au/C2004A00818/latest/text": "corporations-act-2001-latest",
        "https://www.legislation.gov.au/C2004A03712/latest/text": "privacy-act-1988-latest",
        "https://www.oaic.gov.au/__data/assets/pdf_file/0032/263777/12-May-Consolidated-APP-Guidelines-Updated-Chapter-3.pdf": "oaic-app-guidelines-chapter-3",
        "https://www.oaic.gov.au/privacy/australian-privacy-principles/australian-privacy-principles-guidelines": "oaic-app-guidelines-web",
    }
    base_url = url.split("#", 1)[0]
    return mapping.get(base_url)


def build_retrieval() -> Path:
    source = ROOT / "artifacts/goldset/retrieval/v4"
    target = ROOT / "artifacts/goldset/retrieval/v5"
    target.mkdir(parents=True, exist_ok=True)
    for name in ("corpus.jsonl", "queries.jsonl"):
        shutil.copyfile(source / name, target / name)

    corpus_bytes = (target / "corpus.jsonl").read_bytes()
    corpus_base: dict[str, Any] = {
        "corpus_id": "retrieval-corpus-v5-public-official",
        "version": "v5",
        "governance_basis": "downloaded rights-cleared public Australian legislation/OAIC sources plus synthetic safety fixtures; evaluation-only",
        "records_file": "corpus.jsonl",
        "records_sha256": sha256(corpus_bytes),
    }
    corpus_manifest = {
        **corpus_base,
        "corpus_manifest_sha256": sha256(
            json.dumps(corpus_base, sort_keys=True, separators=(",", ":")).encode()
        ),
        "raw_source_manifest_sha256": raw_manifest_hash(),
    }
    write_json(target / "corpus-manifest.json", corpus_manifest)

    query_bytes = (target / "queries.jsonl").read_bytes()
    dataset_base: dict[str, Any] = {
        "dataset_id": "retrieval-gold-v5-downloaded-public-official",
        "version": "v5",
        "governance_basis": "downloaded rights-cleared public Australian legislation/OAIC sources plus synthetic safety fixtures; evaluation-only",
        "queries_file": "queries.jsonl",
        "queries_sha256": sha256(query_bytes),
        "corpus_manifest_sha256": corpus_manifest["corpus_manifest_sha256"],
        "experiment_protocol_sha256": PROTOCOL_HASH,
    }
    write_json(
        target / "manifest.json",
        {
            **dataset_base,
            "corpus_manifest_file": "corpus-manifest.json",
            "raw_source_manifest_sha256": raw_manifest_hash(),
            "dataset_sha256": sha256(
                json.dumps(dataset_base, sort_keys=True, separators=(",", ":")).encode()
            ),
        },
    )
    sources = json.loads((source / "sources.json").read_text(encoding="utf-8"))
    for source_record in sources.get("sources", []):
        if isinstance(source_record, dict):
            source_id = raw_source_id_for_url(str(source_record.get("url", "")))
            if source_id:
                source_record["raw_source_id"] = source_id
    write_json(
        target / "sources.json",
        {
            **sources,
            "dataset_id": "retrieval-gold-v5-downloaded-public-official",
            "raw_source_manifest": "../../raw_sources/v1/manifest.json",
            "raw_source_manifest_sha256": raw_manifest_hash(),
            "rights_review_status": "candidate_for_manual_review",
        },
    )
    (target / "README.md").write_text(
        "# Retrieval Gold Set v5（下载源绑定候选）\n\n"
        "本版本沿用已验证的多分区查询和权威摘录，并绑定 `artifacts/goldset/raw_sources/v1` "
        "中的未切片官方法规/指南文件。原始文件只用于可追溯和离线重建，不进入生产知识库。\n\n"
        "`manifest.json`、`corpus-manifest.json` 和 `sources.json` 均记录原始源 manifest 哈希。"
        "该版本仍是 evaluation-only，不能创建正式 Collection、切换 Alias 或批准运行时参数。\n",
        encoding="utf-8",
    )
    return target


def build_document_ocr() -> Path:
    source = ROOT / "artifacts/goldset/document_ocr/v3"
    target = ROOT / "artifacts/goldset/document_ocr/v4"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / "pages.jsonl", target / "pages.jsonl")
    pages_bytes = (target / "pages.jsonl").read_bytes()
    dataset_base: dict[str, Any] = {
        "dataset_id": "document-ocr-v4-downloaded-public-and-synthetic",
        "version": "v4",
        "governance_basis": "downloaded rights-cleared OAIC public PDF plus synthetic OCR safety fixtures; evaluation-only",
        "pages_file": "pages.jsonl",
        "pages_sha256": sha256(pages_bytes),
        "experiment_protocol_sha256": PROTOCOL_HASH,
    }
    write_json(
        target / "manifest.json",
        {
            **dataset_base,
            "raw_source_manifest_sha256": raw_manifest_hash(),
            "dataset_sha256": sha256(
                json.dumps(dataset_base, sort_keys=True, separators=(",", ":")).encode()
            ),
        },
    )
    write_json(
        target / "sources.json",
        {
            "retrieved_at_utc": json.loads(RAW_MANIFEST.read_text(encoding="utf-8"))["retrieved_at_utc"],
            "raw_source_manifest": "../../raw_sources/v1/manifest.json",
            "raw_source_manifest_sha256": raw_manifest_hash(),
            "official_pdf_source_id": "oaic-app-guidelines-chapter-3",
            "synthetic_fixtures": [
                "synthetic-capacity-v3",
                "synthetic-business-uat-v3",
                "synthetic-hard-safety-v3",
                "synthetic-holdout-v3",
            ],
            "rights_review_status": "candidate_for_manual_review",
            "production_knowledge_approval": False,
        },
    )
    (target / "README.md").write_text(
        "# Document/OCR Gold Set v4（下载源绑定候选）\n\n"
        "本版本包含 OAIC 公开 PDF 的连续多页样本和合成安全边界样例。每页仅保存 "
        "`normal` 或 `low_confidence_ocr` 页级质量标签、可选诊断分数和结构 locator；"
        "不保存逐词、逐块或单元格 confidence。\n\n"
        "未切片 PDF 位于 `artifacts/goldset/raw_sources/v1`，通过 manifest 哈希绑定。"
        "该数据集仅用于 Plan 03 evaluation-only 评测。\n",
        encoding="utf-8",
    )
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-manifest", type=Path, default=RAW_MANIFEST)
    args = parser.parse_args()
    if args.raw_manifest != RAW_MANIFEST:
        raise SystemExit("only the repository raw source manifest is supported")
    if not RAW_MANIFEST.exists():
        raise SystemExit("download raw sources first")
    print(json.dumps({"retrieval": str(build_retrieval()), "document_ocr": str(build_document_ocr())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
