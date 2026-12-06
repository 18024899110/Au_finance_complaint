"""Validate the governed Retrieval Gold Set before any provider is executed."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from packages.evaluation.protocol.validation import load_protocol
from packages.goldset.retrieval.corpus import CorpusValidationError, load_corpus
from packages.goldset.retrieval.dataset import RetrievalDataset, load_dataset

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = PROJECT_ROOT / "artifacts/goldset/retrieval/v2/manifest.json"
DEFAULT_PROTOCOL = PROJECT_ROOT / "artifacts/evaluation/plan01-experiment-protocol-v2.json"
DEFAULT_OUTPUT = PROJECT_ROOT / "artifacts/evaluation/retrieval-goldset-validation-v2.json"


def build_report(*, dataset: RetrievalDataset, protocol_hash: str) -> dict[str, Any]:
    """Create a content-addressed validation receipt, never a retrieval result."""
    partition_counts = Counter(example.split_role.value for example in dataset.examples)
    coverage = sorted({label for example in dataset.examples for label in example.required_coverage_labels})
    source_groups = {
        partition: sorted(
            {example.source_group_id for example in dataset.examples if example.split_role.value == partition}
        )
        for partition in sorted(partition_counts)
    }
    report: dict[str, Any] = {
        "report_schema_version": "1",
        "status": "validated",
        "activation_eligible": False,
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.version,
        "dataset_hash": dataset.dataset_hash,
        "queries_hash": dataset.queries_hash,
        "corpus_manifest_hash": dataset.corpus_manifest_hash,
        "experiment_protocol_hash": protocol_hash,
        "example_count": len(dataset.examples),
        "partition_counts": dict(sorted(partition_counts.items())),
        "source_groups_by_partition": source_groups,
        "coverage_labels": coverage,
    }
    canonical = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    report["report_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return report


def write_report(*, report: Mapping[str, Any], output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(dict(report), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return output


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--protocol", type=Path, default=DEFAULT_PROTOCOL)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--write-report", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    dataset = load_dataset(args.manifest)
    manifest_payload = json.loads(args.manifest.read_text(encoding="utf-8"))
    corpus_manifest_name = manifest_payload.get("corpus_manifest_file")
    if not isinstance(corpus_manifest_name, str) or not corpus_manifest_name:
        raise SystemExit("retrieval Gold Set manifest must reference corpus_manifest_file")
    try:
        corpus = load_corpus(args.manifest.parent / corpus_manifest_name)
    except CorpusValidationError as error:
        raise SystemExit(f"retrieval corpus validation failed: {error}") from error
    if corpus.manifest_hash != dataset.corpus_manifest_hash:
        raise SystemExit("retrieval corpus hash does not match Gold Set manifest")
    protocol = load_protocol(args.protocol)
    if dataset.protocol_hash != protocol.protocol_hash:
        raise SystemExit("retrieval Gold Set protocol hash does not match the supplied protocol")
    report = build_report(dataset=dataset, protocol_hash=protocol.protocol_hash)
    if args.write_report:
        print(write_report(report=report, output=args.output))
    else:
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
