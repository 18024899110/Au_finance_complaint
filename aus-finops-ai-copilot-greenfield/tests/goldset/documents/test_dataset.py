from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from packages.goldset.documents.dataset import DatasetValidationError, load_dataset
from packages.goldset.protocol import DatasetPartition


def _write_dataset(tmp_path: Path, *, source_group: str = "development-source") -> Path:
    pages = []
    for partition in DatasetPartition:
        pages.append(
            {
                "document_id": f"{partition.value}-document",
                "source_group": source_group if partition is DatasetPartition.DEVELOPMENT else partition.value,
                "partition": partition.value,
                "page_number": 1,
                "source_file_hash": f"hash-{partition.value}",
                "governance_ref": "synthetic://document-ocr-v1",
                "content_classification": "synthetic",
                "coverage_tags": [
                    "native_text",
                    "scanned_text",
                    "mixed_pages",
                    "tables",
                    "images",
                    "rotation",
                    "blur",
                    "low_contrast",
                    "handwriting_unsupported",
                    "blank_pages",
                    "multilingual_noisy_tokens",
                    "maximum_page_boundary",
                    "suspicious_instruction_text",
                ],
                "canonical_text": "Synthetic statement page",
                "locators": {"reading_order": ["p:1"], "table_locators": [], "cell_locators": []},
                "material_fields": [],
                "expected_quality": "normal",
                "expected_suspicious_content": False,
            }
        )
    pages_bytes = "".join(json.dumps(page, sort_keys=True) + "\n" for page in pages).encode()
    (tmp_path / "pages.jsonl").write_bytes(pages_bytes)
    pages_hash = hashlib.sha256(pages_bytes).hexdigest()
    manifest = {
        "dataset_id": "synthetic-document-ocr",
        "version": "v1",
        "governance_basis": "synthetic test data only",
        "pages_file": "pages.jsonl",
        "pages_sha256": pages_hash,
        "experiment_protocol_sha256": "protocol-hash",
    }
    canonical = dict(manifest)
    manifest["dataset_sha256"] = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_loader_accepts_complete_synthetic_dataset(tmp_path: Path) -> None:
    dataset = load_dataset(_write_dataset(tmp_path))

    assert len(dataset.pages) == len(DatasetPartition)
    assert dataset.pages_hash


def test_loader_rejects_hash_mismatch(tmp_path: Path) -> None:
    manifest = _write_dataset(tmp_path)
    (tmp_path / "pages.jsonl").write_text("tampered\n", encoding="utf-8")

    with pytest.raises(DatasetValidationError, match="hash"):
        load_dataset(manifest)


def test_loader_rejects_source_group_leakage(tmp_path: Path) -> None:
    manifest = _write_dataset(tmp_path, source_group="shared-source")
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    pages_path = tmp_path / "pages.jsonl"
    rows = [json.loads(line) for line in pages_path.read_text(encoding="utf-8").splitlines()]
    rows[1]["source_group"] = "shared-source"
    bytes_value = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows).encode()
    pages_path.write_bytes(bytes_value)
    payload["pages_sha256"] = hashlib.sha256(bytes_value).hexdigest()
    canonical = {key: value for key, value in payload.items() if key != "dataset_sha256"}
    payload["dataset_sha256"] = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    manifest.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(DatasetValidationError, match="multiple partitions"):
        load_dataset(manifest)
