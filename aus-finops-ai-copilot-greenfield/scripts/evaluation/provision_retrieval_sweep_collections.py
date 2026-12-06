"""Pre-provision isolated Milvus collections for the Plan 01 sweep.

Runs on the host with the root/Collection Admin credential. The evaluation
container never receives this credential.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from pymilvus import MilvusClient  # type: ignore[import-untyped]

from packages.evaluation.retrieval.candidate_isolation import prepare_candidate_isolation
from packages.evaluation.retrieval.milvus_candidate_provisioner import (
    provision_candidate_collection,
)
from packages.evaluation.retrieval.parameter_sweep import enumerate_candidates
from packages.goldset.retrieval.source_windows import load_source_windows
from scripts.evaluation.run_retrieval_parameter_sweep import _base_configuration

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="optional prefix limit for a resumable batch")
    args = parser.parse_args()
    parameters = json.loads((ROOT / "artifacts/evaluation/plan01-parameter-space-v2.json").read_text(encoding="utf-8"))["bounded_parameter_candidates"]
    parameters = {key: value for key, value in parameters.items() if not key.startswith("ocr_")}
    candidates = enumerate_candidates(parameters, max_candidates=6144)
    if args.limit > 0:
        candidates = candidates[: args.limit]
    protocol = json.loads((ROOT / "artifacts/evaluation/plan01-experiment-protocol-v2.json").read_text(encoding="utf-8"))["protocol_hash"]
    base = _base_configuration(protocol)
    windows = load_source_windows(ROOT / "artifacts/goldset/retrieval/v7/context/manifest.json")
    password = os.environ.get("MILVUS_ROOT_PASSWORD", "")
    if not password:
        raise RuntimeError("MILVUS_ROOT_PASSWORD_required")
    client = MilvusClient(uri=os.environ.get("MILVUS_ADMIN_URI", "http://127.0.0.1:19531"), user="root", password=password)
    created = 0
    for index, candidate in enumerate(candidates, start=1):
        from scripts.evaluation.run_retrieval_parameter_sweep import _configuration_for

        configuration = _configuration_for(base, candidate)
        prepared = prepare_candidate_isolation(bundle=windows, configuration=configuration, seed=101, partition="development", embedding_config_version="plan01-fixed-baseline-v2-dashscope-embedding", retrieval_config_version=candidate.candidate_id)
        if provision_candidate_collection(client=client, config=prepared.collection):
            created += 1
        if index % 100 == 0:
            print(json.dumps({"processed": index, "created": created}, ensure_ascii=False), flush=True)
    print(json.dumps({"status": "completed", "processed": len(candidates), "created": created}, ensure_ascii=False))


if __name__ == "__main__":
    main()
