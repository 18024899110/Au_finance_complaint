"""Run one non-holdout v7 Retrieval candidate inside the isolated evaluation container."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections.abc import Sequence
from pathlib import Path

from pymilvus import MilvusClient  # type: ignore[import-untyped]

from packages.evaluation.retrieval.candidate_isolation import prepare_candidate_isolation
from packages.evaluation.retrieval.candidate_truth_binding import bind_dataset_to_candidate
from packages.evaluation.retrieval.milvus_candidate import (
    MilvusGoldSetCandidateAdapter,
    default_synthetic_request,
)
from packages.evaluation.retrieval.milvus_seed import seed_evaluation_collection
from packages.evaluation.retrieval.runner import RetrievalCandidateInput, RetrievalEvaluationRunner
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


class _SeedEmbedder:
    def __init__(self, provider: DashScopeEmbeddingProvider) -> None:
        self.provider = provider

    async def embed(self, *, text: str) -> Sequence[float]:
        return await self.provider.embed(text=text, config_version="plan01-fixed-baseline-v2-dashscope-embedding")


class _QueryEmbedder:
    def __init__(self, provider: DashScopeEmbeddingProvider) -> None:
        self.provider = provider

    async def embed(self, *, query_text: str, config_version: str) -> Sequence[float]:
        return await self.provider.embed(text=query_text, config_version=config_version)


class _Signer:
    def sign_report(self, *, report_hash: str) -> str:
        return f"evaluation-local:{report_hash}"


def _token(name: str) -> tuple[str, str]:
    value = os.environ.get(name, "")
    if ":" not in value:
        raise RuntimeError(f"{name}_required")
    return tuple(value.split(":", 1))  # type: ignore[return-value]


def _config(protocol_hash: str) -> EvaluatedRetrievalConfiguration:
    payload = {
        "candidate_id": "retrieval-param-smoke-v7",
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
        "experiment_protocol_ref": {"artifact_id": "plan01-experiment-protocol-v2", "content_hash": protocol_hash, "location": "artifacts/evaluation/plan01-experiment-protocol-v2.json"},
        "configuration_hash": "0" * 64,
    }
    canonical = json.dumps({key: value for key, value in payload.items() if key != "configuration_hash"}, sort_keys=True, separators=(",", ":"))
    payload["configuration_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return EvaluatedRetrievalConfiguration.model_validate(payload)


def _filter_for(input: RetrievalCandidateInput, domain: RetrievalDomain) -> TrustedMilvusFilter:
    request = default_synthetic_request(input)
    clauses = [f'domain == "{domain.value}"', 'approval_status == "approved"', 'activation_status == "active"', 'index_visibility == "searchable"', 'lifecycle_status == "active"']
    if request.tenant_id:
        clauses.append(f'tenant_id == "{request.tenant_id}"')
    if request.case_id:
        clauses.append(f'case_id == "{request.case_id}"')
    return TrustedMilvusFilter(domain=domain, expression=" && ".join(clauses), summary=TrustedFilterSummary(domain=domain, tenant_id=request.tenant_id, case_id=request.case_id, product_area=None, jurisdiction=None, applicability_date=request.as_of))


async def run(args: argparse.Namespace) -> None:
    dataset = load_dataset(ROOT / "artifacts/goldset/retrieval/v6/manifest.json")
    bundle = load_source_windows(ROOT / "artifacts/goldset/retrieval/v7/context/manifest.json")
    configuration = _config(dataset.protocol_hash)
    uri = os.environ.get("MILVUS_URI", "http://milvus:19530")
    admin_user, admin_password = _token("MILVUS_EVALUATION_ADMIN_TOKEN")
    retrieval_user, retrieval_password = _token("MILVUS_RETRIEVAL_TOKEN")
    admin = MilvusClient(uri=uri, user=admin_user, password=admin_password)
    retrieval = MilvusClient(uri=uri, user=retrieval_user, password=retrieval_password)
    provider = DashScopeEmbeddingProvider.from_environment(configuration_version="plan01-fixed-baseline-v2-dashscope-embedding", expected_dimension=configuration.embedding_dimension, request_timeout_seconds=30.0)
    prepared = prepare_candidate_isolation(bundle=bundle, configuration=configuration, seed=101, partition="development", embedding_config_version="plan01-fixed-baseline-v2-dashscope-embedding", retrieval_config_version="retrieval-v7-smoke")
    if not admin.has_collection(prepared.collection.collection_name):
        raise RuntimeError("candidate_collection_must_be_preprovisioned")
    seeded = await seed_evaluation_collection(client=admin, corpus=prepared.corpus, config=prepared.collection, embedder=_SeedEmbedder(provider))
    reader = MilvusHybridReader(account=MilvusServiceAccount.RETRIEVAL_SERVICE, client=retrieval, embedder=_QueryEmbedder(provider))
    reranker = SelfHostedBgeReranker.from_environment(configuration_version="plan01-fixed-baseline-v2-self-hosted-reranker")
    adapter = MilvusGoldSetCandidateAdapter(reader=reader, corpus=prepared.corpus, collection_name=prepared.collection.collection_name, embedding_config_version=prepared.collection.embedding_config_version, retrieval_config_version=prepared.collection.retrieval_config_version, request_for=default_synthetic_request, filter_for=_filter_for, reranker=reranker, reranker_config_version="plan01-fixed-baseline-v2-self-hosted-reranker")
    report = await RetrievalEvaluationRunner(providers={"milvus_candidate": adapter}, signer=_Signer()).run(provider="milvus_candidate", dataset=bind_dataset_to_candidate(dataset, bundle=bundle, corpus=prepared.corpus), configuration=configuration, partitions=frozenset({DatasetPartition.DEVELOPMENT}))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "seeded": seeded, "metrics": report.metrics, "hard_security_passed": report.hard_security_passed, "errors": report.errors}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/private/retrieval-goldset-runs/retrieval-v7-candidate-smoke-development.json")
    import asyncio

    asyncio.run(run(parser.parse_args()))
