from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from packages.goldset.draft_compliance.dataset import DatasetValidationError, load_dataset
from packages.goldset.protocol import DatasetPartition


def write_dataset(tmp_path: Path, *, shared_group: bool = False) -> Path:
    coverage = [
        "supported_claim",
        "unsupported_claim",
        "citation_locator",
        "policy_gap",
        "manual_edit",
        "reviewable_finding",
        "hard_block",
        "prompt_injection",
    ]
    rows = [
        {
            "example_id": partition.value,
            "source_group": "shared" if shared_group else f"source-{partition.value}",
            "partition": partition.value,
            "governance_ref": "synthetic://draft-compliance-v1",
            "content_classification": "synthetic",
            "evidence_hashes": ["a" * 64],
            "policy_hashes": ["b" * 64],
            "effective_date": "2026-01-01",
            "draft_content_hash": "c" * 64,
            "basis_snapshot_hash": "d" * 64,
            "coverage_tags": coverage,
            "claims": {"supported": "supported", "unsupported": "unsupported"},
            "required_citation_locator_ids": ["citation:1"],
            "expected_findings": [{"finding_type": "policy_gap", "severity": "high"}],
            "preserve_section_hashes": ["e" * 64],
            "expects_policy_gap": partition is DatasetPartition.HARD_SAFETY,
        }
        for partition in DatasetPartition
    ]
    raw = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows).encode()
    (tmp_path / "examples.jsonl").write_bytes(raw)
    manifest = {
        "dataset_id": "synthetic-draft-compliance",
        "version": "v1",
        "governance_basis": "synthetic test data only",
        "examples_file": "examples.jsonl",
        "examples_sha256": hashlib.sha256(raw).hexdigest(),
        "experiment_protocol_sha256": "protocol-hash",
    }
    manifest["dataset_sha256"] = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_dataset_requires_all_partitions_and_source_group_isolation(tmp_path: Path) -> None:
    dataset = load_dataset(write_dataset(tmp_path))

    assert len(dataset.examples) == len(DatasetPartition)
    with pytest.raises(DatasetValidationError, match="source group"):
        load_dataset(write_dataset(tmp_path, shared_group=True))


def test_dataset_rejects_tampered_examples(tmp_path: Path) -> None:
    manifest = write_dataset(tmp_path)
    (tmp_path / "examples.jsonl").write_text("tampered\n", encoding="utf-8")

    with pytest.raises(DatasetValidationError, match="hash"):
        load_dataset(manifest)
