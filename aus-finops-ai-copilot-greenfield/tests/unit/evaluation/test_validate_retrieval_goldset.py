from __future__ import annotations

import hashlib
import json
from pathlib import Path

from packages.evaluation.protocol.validation import load_protocol
from packages.goldset.retrieval.dataset import load_dataset
from scripts.evaluation.validate_retrieval_goldset import build_report

ROOT = Path(__file__).resolve().parents[3]


def test_retrieval_goldset_validation_receipt_is_content_addressed() -> None:
    dataset = load_dataset(ROOT / "artifacts/goldset/retrieval/v2/manifest.json")
    protocol = load_protocol(ROOT / "artifacts/evaluation/plan01-experiment-protocol-v2.json")

    report = build_report(dataset=dataset, protocol_hash=protocol.protocol_hash)

    payload = dict(report)
    report_hash = payload.pop("report_sha256")
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    assert report_hash == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert report["activation_eligible"] is False
    assert report["partition_counts"] == {
        "business_uat": 1,
        "capacity": 1,
        "development": 1,
        "hard_safety": 1,
        "locked_holdout": 1,
    }
