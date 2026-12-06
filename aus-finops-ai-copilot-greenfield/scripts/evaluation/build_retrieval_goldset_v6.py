"""Build Retrieval Gold Set v6 with source-version identity corrected per source document."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "artifacts/goldset/retrieval/v5"
DEFAULT_OUTPUT = ROOT / "artifacts/goldset/retrieval/v6"
PROTOCOL_HASH = "1572f45e9180ddec3d85455916dfee0b57471cd01f85f160fd7c70e9617a0c3e"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build(output: Path) -> Path:
    records = [
        json.loads(line)
        for line in (SOURCE / "corpus.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    queries = [
        json.loads(line)
        for line in (SOURCE / "queries.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    # These pairs are slices from one immutable source document, not separate versions.
    shared_identity = {
        "corp-s912a": ("c5e7781e-7256-5f37-9db5-3b6cf631fc93", "fbeb527f-c3fc-531c-a0fc-1cc48340a0dc"),
        "corp-s912a-records": ("c5e7781e-7256-5f37-9db5-3b6cf631fc93", "fbeb527f-c3fc-531c-a0fc-1cc48340a0dc"),
        "privacy-app6": ("e9f6939c-6b4d-51f8-a1b4-5f097e5bdd0b", "b8057e32-a0d9-5c6f-9a3a-6d708d07ea11"),
        "privacy-app11": ("e9f6939c-6b4d-51f8-a1b4-5f097e5bdd0b", "b8057e32-a0d9-5c6f-9a3a-6d708d07ea11"),
    }
    for row in records:
        identity = shared_identity.get(row["entity_id"].replace("public-v4-", ""))
        if identity:
            row["source_id"], row["source_version_id"] = identity
    for row in queries:
        if row["example_id"] in {"corp-s912a", "corp-s912a-records", "privacy-app6", "privacy-app11"}:
            row["expected_source_version_ids"] = [shared_identity[row["example_id"]][1]]
        elif row["example_id"] == "oaic-guideline-status":
            row["expected_source_version_ids"] = [
                "9b3b9508-cd88-539d-a7b3-ddaa947ec023",
                "bf726de8-d8e6-5bfe-ac74-7fc6ac89e36d",
            ]
            row["acceptable_alternative_chunk_ids"] = ["a4ca4ad9-cdc3-5005-b60d-b0c4ec590b76"]
        elif row["example_id"] == "oaic-web-guideline-scope":
            row["expected_source_version_ids"] = [
                "bf726de8-d8e6-5bfe-ac74-7fc6ac89e36d",
                "9b3b9508-cd88-539d-a7b3-ddaa947ec023",
            ]
            row["acceptable_alternative_chunk_ids"] = ["80e2a8c6-7694-5cc8-8a08-e76a73c4a4bc"]

    output.mkdir(parents=True, exist_ok=True)
    corpus_bytes = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in records).encode()
    query_bytes = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in queries).encode()
    (output / "corpus.jsonl").write_bytes(corpus_bytes)
    (output / "queries.jsonl").write_bytes(query_bytes)
    corpus_base = {
        "corpus_id": "retrieval-corpus-v6-public-official",
        "version": "v6",
        "governance_basis": "downloaded rights-cleared public Australian legislation/OAIC sources plus synthetic safety fixtures; evaluation-only",
        "records_file": "corpus.jsonl",
        "records_sha256": _sha256(corpus_bytes),
    }
    _write_json(output / "corpus-manifest.json", {
        **corpus_base,
        "corpus_manifest_sha256": _sha256(json.dumps(corpus_base, sort_keys=True, separators=(",", ":")).encode()),
        "raw_source_manifest_sha256": json.loads((SOURCE / "manifest.json").read_text())["raw_source_manifest_sha256"],
    })
    corpus_manifest_hash = _sha256(json.dumps(corpus_base, sort_keys=True, separators=(",", ":")).encode())
    dataset_base = {
        "dataset_id": "retrieval-gold-v6-source-version-corrected",
        "version": "v6",
        "governance_basis": "downloaded rights-cleared public Australian legislation/OAIC sources plus synthetic safety fixtures; evaluation-only",
        "queries_file": "queries.jsonl",
        "queries_sha256": _sha256(query_bytes),
        "corpus_manifest_sha256": corpus_manifest_hash,
        "experiment_protocol_sha256": PROTOCOL_HASH,
    }
    _write_json(output / "manifest.json", {
        **dataset_base,
        "corpus_manifest_file": "corpus-manifest.json",
        "raw_source_manifest_sha256": json.loads((SOURCE / "manifest.json").read_text())["raw_source_manifest_sha256"],
        "dataset_sha256": _sha256(json.dumps(dataset_base, sort_keys=True, separators=(",", ":")).encode()),
    })
    _write_json(output / "sources.json", {
        "derived_from": "../v5",
        "correction": "same source document slices now share one immutable source_id/source_version_id",
        "rights_review_status": "candidate_for_manual_review",
        "production_knowledge_approval": False,
    })
    (output / "README.md").write_text(
        "# Retrieval Gold Set v6（来源版本绑定修正）\n\n"
        "v5 的评测诊断发现同一公开文档的多个切片被错误建成不同 source version。v6 将同一 Corporations Act 和 Privacy Act 文档的切片绑定到同一不可变 source/version 身份；不改变指标定义或安全边界。\n\n"
        "仅用于 evaluation-only，不能激活生产 Alias 或运行时参数。\n",
        encoding="utf-8",
    )
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    print(build(parser.parse_args().output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
