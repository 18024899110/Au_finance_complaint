from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from packages.goldset.retrieval.corpus import CorpusValidationError, load_corpus

ROOT = Path(__file__).resolve().parents[3]


def test_v2_corpus_is_content_addressed_and_scope_safe() -> None:
    corpus = load_corpus(ROOT / "artifacts/goldset/retrieval/v2/corpus-manifest.json")

    assert len(corpus.records) == 6
    assert corpus.manifest_hash == "badae03eb1e670b958c23a53262346e6a651999f4661dbb8bf6740ce31828ed2"
    assert all(record.canonical_text for record in corpus.records)
    assert all(
        record.tenant_id is None
        for record in corpus.records
        if record.domain.value == "official_policy"
    )


def test_corpus_rejects_tampered_records(tmp_path: Path) -> None:
    source = ROOT / "artifacts/goldset/retrieval/v2"
    records = (source / "corpus.jsonl").read_text(encoding="utf-8")
    (tmp_path / "corpus.jsonl").write_text(records + "\n", encoding="utf-8")
    manifest = json.loads((source / "corpus-manifest.json").read_text(encoding="utf-8"))
    (tmp_path / "corpus-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(CorpusValidationError, match="records hash"):
        load_corpus(tmp_path / "corpus-manifest.json")


def test_corpus_rejects_searchable_unapproved_record(tmp_path: Path) -> None:
    source = ROOT / "artifacts/goldset/retrieval/v2"
    rows = [json.loads(line) for line in (source / "corpus.jsonl").read_text().splitlines()]
    rows[0]["approval_status"] = "pending_review"
    records = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows)
    (tmp_path / "corpus.jsonl").write_bytes(records.encode("utf-8"))
    manifest = json.loads((source / "corpus-manifest.json").read_text(encoding="utf-8"))
    records_hash = hashlib.sha256(records.encode()).hexdigest()
    manifest["records_sha256"] = records_hash
    canonical = {
        key: manifest[key]
        for key in ("corpus_id", "version", "governance_basis", "records_file")
    }
    canonical["records_sha256"] = records_hash
    manifest["corpus_manifest_sha256"] = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    (tmp_path / "corpus-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(CorpusValidationError, match="unapproved"):
        load_corpus(tmp_path / "corpus-manifest.json")
