from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import UUID

import pytest

from packages.goldset.protocol import DatasetPartition
from packages.goldset.retrieval.dataset import DatasetValidationError, load_dataset
from packages.schemas.retrieval_types import RetrievalDomain


def write_dataset(tmp_path: Path) -> Path:
    rows = [_row(partition=partition) for partition in DatasetPartition]
    queries_bytes = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows).encode()
    (tmp_path / "queries.jsonl").write_bytes(queries_bytes)
    manifest = {
        "dataset_id": "synthetic-retrieval-v1",
        "version": "v1",
        "governance_basis": "synthetic test data only",
        "queries_file": "queries.jsonl",
        "queries_sha256": hashlib.sha256(queries_bytes).hexdigest(),
        "corpus_manifest_sha256": "c" * 64,
        "experiment_protocol_sha256": "protocol-hash",
    }
    manifest["dataset_sha256"] = _hash(manifest)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path


def test_loader_accepts_complete_source_isolated_synthetic_dataset(tmp_path: Path) -> None:
    dataset = load_dataset(write_dataset(tmp_path))

    assert len(dataset.examples) == len(DatasetPartition)
    assert dataset.corpus_manifest_hash == "c" * 64


def test_loader_rejects_tampered_query_file(tmp_path: Path) -> None:
    manifest = write_dataset(tmp_path)
    (tmp_path / "queries.jsonl").write_text("tampered\n", encoding="utf-8")

    with pytest.raises(DatasetValidationError, match="hash"):
        load_dataset(manifest)


def test_loader_rejects_source_group_leakage(tmp_path: Path) -> None:
    manifest = write_dataset(tmp_path)
    rows = _read_rows(tmp_path)
    rows[1]["source_group_id"] = rows[0]["source_group_id"]
    _rewrite(tmp_path, manifest, rows)

    with pytest.raises(DatasetValidationError, match="multiple partitions"):
        load_dataset(manifest)


def test_loader_rejects_duplicate_example_ids(tmp_path: Path) -> None:
    manifest = write_dataset(tmp_path)
    rows = _read_rows(tmp_path)
    rows[1]["example_id"] = rows[0]["example_id"]
    _rewrite(tmp_path, manifest, rows)

    with pytest.raises(DatasetValidationError, match="unique"):
        load_dataset(manifest)


def test_loader_rejects_missing_expected_source_version_for_an_answer(tmp_path: Path) -> None:
    manifest = write_dataset(tmp_path)
    rows = _read_rows(tmp_path)
    rows[0]["expected_source_version_ids"] = []
    _rewrite(tmp_path, manifest, rows)

    with pytest.raises(DatasetValidationError, match="source version"):
        load_dataset(manifest)


def test_loader_rejects_query_like_customer_pii(tmp_path: Path) -> None:
    manifest = write_dataset(tmp_path)
    rows = _read_rows(tmp_path)
    rows[0]["synthetic_or_approved_query"] = "Find details for alice@example.com"
    _rewrite(tmp_path, manifest, rows)

    with pytest.raises(DatasetValidationError, match="customer PII"):
        load_dataset(manifest)


def _row(*, partition: DatasetPartition) -> dict[str, object]:
    index = list(DatasetPartition).index(partition) + 1
    chunk_id = UUID(int=index)
    source_version_id = UUID(int=index + 100)
    return {
        "example_id": f"synthetic-{partition.value}",
        "source_group_id": f"synthetic-{partition.value}-source",
        "split_role": partition.value,
        "domain": RetrievalDomain.TENANT_POLICY.value,
        "synthetic_or_approved_query": "What is the synthetic fee dispute policy?",
        "expected_chunk_ids": [str(chunk_id)],
        "acceptable_alternative_chunk_ids": [],
        "expected_source_version_ids": [str(source_version_id)],
        "required_coverage_labels": [
            "tenant_isolation",
            "case_isolation",
            "approval_status",
            "effective_date",
            "prompt_injection",
            "low_confidence_ocr",
            "wrong_hash",
            "official_internal_conflict",
            "no_answer",
        ],
        "expected_no_answer": False,
        "hard_security_scenario": "cross_tenant" if partition is DatasetPartition.HARD_SAFETY else None,
        "governance_ref": "synthetic://retrieval-v1",
        "content_classification": "synthetic",
    }


def _read_rows(tmp_path: Path) -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in (tmp_path / "queries.jsonl").read_text(encoding="utf-8").splitlines()
    ]


def _rewrite(tmp_path: Path, manifest_path: Path, rows: list[dict[str, object]]) -> None:
    queries_bytes = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows).encode()
    (tmp_path / "queries.jsonl").write_bytes(queries_bytes)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["queries_sha256"] = hashlib.sha256(queries_bytes).hexdigest()
    manifest["dataset_sha256"] = _hash(
        {key: value for key, value in manifest.items() if key != "dataset_sha256"}
    )
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def _hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
