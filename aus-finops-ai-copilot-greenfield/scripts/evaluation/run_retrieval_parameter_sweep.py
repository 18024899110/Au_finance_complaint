"""Run the registered Plan 01 retrieval screening/confirmation experiment.

This command is evaluation-only.  It provisions candidate-isolated Milvus
collections and never touches production aliases, runtime configuration, or
the locked holdout partition.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, cast

from pymilvus import MilvusClient  # type: ignore[import-untyped]

from packages.evaluation.retrieval.candidate_runner import run_candidate
from packages.evaluation.retrieval.milvus_candidate import default_synthetic_request
from packages.evaluation.retrieval.parameter_sweep import (
    ParameterCandidate,
    SweepObservation,
    SweepPhase,
    TwoStageSweepPlan,
    enumerate_candidates,
    run_two_stage_parameter_sweep,
)
from packages.evaluation.retrieval.runner import RetrievalCandidateInput
from packages.goldset.protocol import DatasetPartition
from packages.goldset.retrieval.contracts import EvaluatedRetrievalConfiguration
from packages.goldset.retrieval.dataset import load_dataset
from packages.goldset.retrieval.source_windows import load_source_windows
from packages.retrieval.dashscope_embedding import DashScopeEmbeddingProvider
from packages.retrieval.milvus.hybrid_reader import MilvusHybridReader
from packages.retrieval.milvus_access import MilvusServiceAccount
from packages.retrieval.reranker import SelfHostedBgeReranker
from packages.schemas.retrieval_types import (
    RetrievalDomain,
    TrustedFilterSummary,
    TrustedMilvusFilter,
)

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "artifacts/evaluation/plan01-experiment-protocol-v2.json"
PARAMETERS = ROOT / "artifacts/evaluation/plan01-parameter-space-v2.json"
EMBEDDING_CONFIGURATION_VERSION = "plan01-fixed-baseline-v2-dashscope-embedding"
RERANKER_CONFIGURATION_VERSION = "plan01-fixed-baseline-v2-self-hosted-reranker"


class _SeedEmbedder:
    def __init__(self, provider: DashScopeEmbeddingProvider) -> None:
        self.provider = provider
        self._cache: dict[str, list[float]] = {}

    async def embed(self, *, text: str) -> list[float]:
        cached = self._cache.get(text)
        if cached is not None:
            return cached
        vector = list(await self.provider.embed(text=text, config_version=EMBEDDING_CONFIGURATION_VERSION))
        self._cache[text] = vector
        return vector


class _QueryEmbedder:
    def __init__(self, provider: DashScopeEmbeddingProvider) -> None:
        self.provider = provider
        self._cache: dict[tuple[str, str], list[float]] = {}

    async def embed(self, *, query_text: str, config_version: str) -> list[float]:
        key = (query_text, config_version)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        vector = list(await self.provider.embed(text=query_text, config_version=config_version))
        self._cache[key] = vector
        return vector


class _Signer:
    def sign_report(self, *, report_hash: str) -> str:
        return f"evaluation-local:{report_hash}"


def _token(name: str) -> tuple[str, str]:
    value = os.environ.get(name, "")
    if ":" not in value:
        raise RuntimeError(f"{name}_required")
    return tuple(value.split(":", 1))  # type: ignore[return-value]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact_hash(path: Path, field: str) -> str:
    payload = json.loads(path.read_text(encoding="utf-8"))
    value = payload.get(field)
    if not isinstance(value, str) or len(value) != 64:
        raise RuntimeError(f"{path.name}:{field}_required")
    return value


def _base_configuration(dataset_protocol_hash: str) -> EvaluatedRetrievalConfiguration:
    payload: dict[str, Any] = {
        "candidate_id": "retrieval-param-base-v2",
        "embedding_provider": "dashscope_openai_compatible",
        "embedding_model_id": os.environ.get("DASHSCOPE_EMBEDDING_MODEL", "text-embedding-v4"),
        "embedding_dimension": int(os.environ.get("DASHSCOPE_EMBEDDING_DIMENSION", "1024")),
        "reranker_provider": "self_hosted",
        "reranker_model_id": "BAAI/bge-reranker-v2-m3",
        "child_chunk_size": 256,
        "parent_chunk_size": 1024,
        "overlap": 32,
        "dense_limit": 20,
        "bm25_limit": 20,
        "fused_limit": 20,
        "rrf_k": 60,
        "rerank_limit": 10,
        "hnsw_parameters": {"M": 16, "efConstruction": 100, "efSearch": 64},
        "bm25_parameters": {"drop_ratio_build": 0.2},
        "reranker_cutoff": 0.4,
        "neighbor_limit_per_side": 1,
        "context_token_limit": 4096,
        "batch_size": 16,
        "timeout_ms": 30000,
        "experiment_protocol_ref": {
            "artifact_id": "plan01-experiment-protocol-v2",
            "content_hash": dataset_protocol_hash,
            "location": "artifacts/evaluation/plan01-experiment-protocol-v2.json",
        },
        "configuration_hash": "0" * 64,
    }
    return _with_hash(payload)


def _with_hash(payload: dict[str, Any]) -> EvaluatedRetrievalConfiguration:
    canonical = json.dumps(
        {key: value for key, value in payload.items() if key != "configuration_hash"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    payload["configuration_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return EvaluatedRetrievalConfiguration.model_validate(payload)


def _configuration_for(base: EvaluatedRetrievalConfiguration, candidate: ParameterCandidate) -> EvaluatedRetrievalConfiguration:
    payload = base.model_dump()
    payload["candidate_id"] = candidate.candidate_id
    values = candidate.as_dict
    for key in (
        "child_chunk_size", "parent_chunk_size", "overlap", "dense_limit", "bm25_limit",
        "fused_limit", "rrf_k", "rerank_limit", "reranker_cutoff",
    ):
        if key in values:
            payload[key] = values[key]
    hnsw = dict(payload["hnsw_parameters"])
    for key, hnsw_key in (("hnsw_m", "M"), ("hnsw_ef_construction", "efConstruction"), ("hnsw_ef_search", "efSearch")):
        if key in values:
            hnsw[hnsw_key] = values[key]
    payload["hnsw_parameters"] = hnsw
    return _with_hash(payload)


def _filter_for(input: RetrievalCandidateInput, domain: RetrievalDomain) -> TrustedMilvusFilter:
    request = default_synthetic_request(input)
    clauses = [
        f'domain == "{domain.value}"',
        'approval_status == "approved"',
        'activation_status == "active"',
        'index_visibility == "searchable"',
        'lifecycle_status == "active"',
    ]
    if request.tenant_id:
        clauses.append(f'tenant_id == "{request.tenant_id}"')
    if request.case_id:
        clauses.append(f'case_id == "{request.case_id}"')
    return TrustedMilvusFilter(
        domain=domain,
        expression=" && ".join(clauses),
        summary=TrustedFilterSummary(
            domain=domain,
            tenant_id=request.tenant_id,
            case_id=request.case_id,
            product_area=None,
            jurisdiction=None,
            applicability_date=request.as_of,
        ),
    )


def _observation(report: Any, candidate: ParameterCandidate, seed: int, partition: DatasetPartition) -> SweepObservation:
    metrics = {key: float(value) for key, value in report.metrics.items() if isinstance(value, (int, float)) and not isinstance(value, bool)}
    latency = report.resource_observations.get("wall_clock_milliseconds")
    return SweepObservation(
        candidate_id=candidate.candidate_id,
        seed=seed,
        partition=partition,
        metrics=metrics,
        hard_security_passed=report.hard_security_passed,
        latency_milliseconds=float(latency) if latency is not None else None,
        error=";".join(report.errors) if report.errors else None,
    )


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _jsonable(item) for key, item in asdict(cast(Any, value)).items()}
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if hasattr(value, "value") and not isinstance(value, (str, bytes)):
        return value.value
    return value


async def run(args: argparse.Namespace) -> None:
    dataset = load_dataset(ROOT / "artifacts/goldset/retrieval/v6/manifest.json")
    windows = load_source_windows(ROOT / "artifacts/goldset/retrieval/v7/context/manifest.json")
    registered_space = json.loads(PARAMETERS.read_text(encoding="utf-8"))["bounded_parameter_candidates"]
    parameter_space = {
        key: values
        for key, values in registered_space.items()
        if key not in {"ocr_page_quality_threshold", "ocr_suspicious_content_threshold"}
    }
    if args.preflight:
        candidates = enumerate_candidates(
            parameter_space,
            max_candidates=6144,
        )
        print(json.dumps({"status": "preflight_ok", "candidate_count": len(candidates), "locked_holdout": "not_selected"}, ensure_ascii=False))
        return
    protocol_hash = _artifact_hash(PROTOCOL, "protocol_hash")
    base = _base_configuration(protocol_hash)
    admin_user, admin_password = _token("MILVUS_EVALUATION_ADMIN_TOKEN")
    retrieval_user, retrieval_password = _token("MILVUS_RETRIEVAL_TOKEN")
    if os.environ.get("MILVUS_COLLECTIONS_PREPROVISIONED") != "true":
        raise RuntimeError("MILVUS_COLLECTIONS_PREPROVISIONED=true_required")
    uri = os.environ.get("MILVUS_URI", "http://milvus:19530")
    admin = MilvusClient(uri=uri, user=admin_user, password=admin_password)
    retrieval = MilvusClient(uri=uri, user=retrieval_user, password=retrieval_password)
    embedding = DashScopeEmbeddingProvider.from_environment(
        configuration_version=EMBEDDING_CONFIGURATION_VERSION,
        expected_dimension=base.embedding_dimension,
        request_timeout_seconds=30.0,
    )
    reader = MilvusHybridReader(
        account=MilvusServiceAccount.RETRIEVAL_SERVICE,
        client=retrieval,
        embedder=_QueryEmbedder(embedding),
    )
    seed_embedder = _SeedEmbedder(embedding)
    reranker = SelfHostedBgeReranker.from_environment(configuration_version=RERANKER_CONFIGURATION_VERSION)

    async def evaluate(candidate: ParameterCandidate, seed: int, partition: DatasetPartition, phase: SweepPhase) -> SweepObservation:
        configuration = _configuration_for(base, candidate)
        report = await run_candidate(
            dataset=dataset,
            source_windows=windows,
            configuration=configuration,
            seed=seed,
            partition=partition.value,
            embedding_config_version=EMBEDDING_CONFIGURATION_VERSION,
            reranker_config_version=RERANKER_CONFIGURATION_VERSION,
            provision_client=admin,
            seed_client=admin,
            embedder=seed_embedder,
            reader=reader,
            signer=_Signer(),
            request_for=default_synthetic_request,
            filter_for=_filter_for,
            reranker=reranker,
            collection_preprovisioned=True,
        )
        return _observation(report, candidate, seed, partition)

    plan = TwoStageSweepPlan(
        screening_seeds=(101, 202, 303),
        screening_partitions=(DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
        confirmation_seeds=(404, 505, 606),
        confirmation_partitions=(DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
        confirmation_candidate_count=24,
        primary_metric="recall_at_fused_limit",
        minimum_primary_metric=0.9,
    )
    result = await run_two_stage_parameter_sweep(
        candidate_space=parameter_space,
        plan=plan,
        evaluate=evaluate,
        protocol_hash=protocol_hash,
        dataset_manifest_hash=dataset.dataset_hash,
        candidate_space_hash=_artifact_hash(PARAMETERS, "parameter_space_sha256"),
        max_candidates=6144,
        approved_candidate_ref=None,
        checkpoint_path=args.checkpoint,
        max_concurrency=4,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(_jsonable(result), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": "completed", "output": str(args.output), "selected_candidate_id": result.selected_candidate_id}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/private/retrieval-goldset-runs/retrieval-parameter-sweep-development.json")
    parser.add_argument("--preflight", action="store_true", help="validate the registered space without contacting Milvus")
    parser.add_argument("--checkpoint", type=Path, default=ROOT / "artifacts/private/retrieval-goldset-runs/retrieval-parameter-sweep-checkpoint.json")
    asyncio.run(run(parser.parse_args()))
