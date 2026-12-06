"""Run an evaluation-only retrieval Gold Set trial against an isolated Milvus collection."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pymilvus import MilvusClient  # type: ignore[import-untyped]

from packages.evaluation.protocol.validation import load_protocol
from packages.evaluation.retrieval.milvus_candidate import (
    MilvusGoldSetCandidateAdapter,
    default_synthetic_request,
)
from packages.evaluation.retrieval.milvus_seed import (
    EvaluationCollectionConfig,
    provision_and_seed,
)
from packages.evaluation.retrieval.runner import RetrievalCandidateInput, RetrievalEvaluationRunner
from packages.goldset.documents.contracts import EvaluationArtifactRef
from packages.goldset.protocol import DatasetPartition
from packages.goldset.retrieval.contracts import EvaluatedRetrievalConfiguration
from packages.goldset.retrieval.corpus import load_corpus
from packages.goldset.retrieval.dataset import load_dataset
from packages.retrieval.dashscope_embedding import DashScopeEmbeddingProvider
from packages.retrieval.milvus.hybrid_reader import MilvusHybridReader
from packages.retrieval.milvus_access import MilvusServiceAccount
from packages.retrieval.reranker import SelfHostedBgeReranker
from packages.schemas.retrieval_types import (
    RetrievalDomain,
    TrustedFilterSummary,
    TrustedMilvusFilter,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = PROJECT_ROOT / "artifacts/goldset/retrieval/v2/manifest.json"
DEFAULT_CORPUS = PROJECT_ROOT / "artifacts/goldset/retrieval/v2/corpus-manifest.json"
DEFAULT_PROTOCOL = PROJECT_ROOT / "artifacts/evaluation/plan01-experiment-protocol-v2.json"
DEFAULT_COLLECTION = "eval_retrieval_gold_v2"
EMBEDDING_VERSION = "plan01-fixed-baseline-v2-dashscope-embedding"
RETRIEVAL_VERSION = "evaluation-retrieval-v1"
RERANKER_VERSION = "plan01-fixed-baseline-v2-self-hosted-reranker"
LOCAL_ENVIRONMENT_KEYS = frozenset(
    {
        "DASHSCOPE_API_KEY",
        "DASHSCOPE_BASE_URL",
        "DASHSCOPE_EMBEDDING_MODEL",
        "DASHSCOPE_EMBEDDING_DIMENSION",
        "MILVUS_EVALUATION_ADMIN_TOKEN",
        "MILVUS_RETRIEVAL_TOKEN",
        "MILVUS_URI",
        "RERANKER_MODEL_ID",
        "RERANKER_MODEL_PATH",
        "RERANKER_DEVICE",
    }
)


class _QueryEmbedder:
    def __init__(self, provider: DashScopeEmbeddingProvider) -> None:
        self._provider = provider

    async def embed(self, *, query_text: str, config_version: str) -> Sequence[float]:
        return await self._provider.embed(text=query_text, config_version=config_version)


class _SeedEmbedder:
    def __init__(self, provider: DashScopeEmbeddingProvider, config_version: str) -> None:
        self._provider = provider
        self._config_version = config_version

    async def embed(self, *, text: str) -> Sequence[float]:
        return await self._provider.embed(text=text, config_version=self._config_version)


class _Signer:
    def sign_report(self, *, report_hash: str) -> str:
        return f"evaluation-local:{report_hash}"


def _token(name: str) -> tuple[str, str]:
    raw = os.environ.get(name, "")
    if ":" not in raw:
        raise RuntimeError(f"{name}_required_as_user_colon_password")
    user, password = raw.split(":", 1)
    if not user or not password:
        raise RuntimeError(f"{name}_invalid")
    return user, password


def _load_environment(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        if key.strip() in LOCAL_ENVIRONMENT_KEYS:
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _filter_for(input: RetrievalCandidateInput, domain: RetrievalDomain) -> TrustedMilvusFilter:
    request = default_synthetic_request(input)
    clauses = [
        f'domain == "{domain.value}"',
        'approval_status == "approved"',
        'activation_status == "active"',
        'index_visibility == "searchable"',
        'lifecycle_status == "active"',
    ]
    if request.tenant_id is not None:
        clauses.append(f'tenant_id == "{request.tenant_id}"')
    if request.case_id is not None:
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


def _configuration(
    protocol_hash: str,
    *,
    fused_limit: int = 20,
    rerank_limit: int = 20,
    reranker_cutoff: float = 0.4,
) -> EvaluatedRetrievalConfiguration:
    payload: dict[str, object] = {
        "candidate_id": "milvus-dashscope-fixed-v1",
        "embedding_provider": "dashscope_openai_compatible",
        "embedding_model_id": "text-embedding-v4",
        "embedding_dimension": 1024,
        "reranker_provider": "self_hosted",
        "reranker_model_id": "BAAI/bge-reranker-v2-m3",
        "child_chunk_size": 512,
        "parent_chunk_size": 2048,
        "overlap": 64,
        "dense_limit": 20,
        "bm25_limit": 20,
        "fused_limit": fused_limit,
        "rrf_k": 60,
        "rerank_limit": rerank_limit,
        "hnsw_parameters": {"M": 16, "efSearch": 64},
        "bm25_parameters": {"drop_ratio_build": 0.2},
        "reranker_cutoff": reranker_cutoff,
        "neighbor_limit_per_side": 1,
        "context_token_limit": 4096,
        "batch_size": 16,
        "timeout_ms": 30000,
    }
    config_hash = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return EvaluatedRetrievalConfiguration(
        candidate_id="milvus-dashscope-fixed-v1",
        embedding_provider="dashscope_openai_compatible",
        embedding_model_id="text-embedding-v4",
        embedding_dimension=1024,
        reranker_provider="self_hosted",
        reranker_model_id="BAAI/bge-reranker-v2-m3",
        child_chunk_size=512,
        parent_chunk_size=2048,
        overlap=64,
        dense_limit=20,
        bm25_limit=20,
        fused_limit=fused_limit,
        rrf_k=60,
        rerank_limit=rerank_limit,
        hnsw_parameters={"M": 16, "efSearch": 64},
        bm25_parameters={"drop_ratio_build": 0.2},
        reranker_cutoff=reranker_cutoff,
        neighbor_limit_per_side=1,
        context_token_limit=4096,
        batch_size=16,
        timeout_ms=30000,
        experiment_protocol_ref=EvaluationArtifactRef(
            artifact_id="plan01-experiment-protocol-v2",
            content_hash=protocol_hash,
            location="artifacts/evaluation/plan01-experiment-protocol-v2.json",
        ),
        configuration_hash=config_hash,
    )


async def run_trial(args: argparse.Namespace) -> Any:
    _load_environment(args.env_file)
    protocol = load_protocol(args.protocol)
    dataset = load_dataset(args.dataset)
    corpus = load_corpus(args.corpus)
    if dataset.protocol_hash != protocol.protocol_hash:
        raise RuntimeError("dataset_protocol_hash_mismatch")
    partition_values = args.partition or [DatasetPartition.DEVELOPMENT.value]
    partitions = frozenset(DatasetPartition(value) for value in partition_values)
    if DatasetPartition.LOCKED_HOLDOUT in partitions and not args.approved_candidate_ref:
        raise RuntimeError("locked_holdout_requires_approved_candidate_ref")
    admin_user, admin_password = _token("MILVUS_EVALUATION_ADMIN_TOKEN")
    retrieval_user, retrieval_password = _token("MILVUS_RETRIEVAL_TOKEN")
    uri = os.environ.get("MILVUS_URI", "http://127.0.0.1:19531")
    admin_client = MilvusClient(uri=uri, user=admin_user, password=admin_password)
    retrieval_client = MilvusClient(uri=uri, user=retrieval_user, password=retrieval_password)
    collection_config = EvaluationCollectionConfig(
        collection_name=args.collection,
        dense_dimension=1024,
        hnsw_m=16,
        hnsw_ef_construction=100,
        sparse_drop_ratio_build=0.2,
        embedding_config_version=EMBEDDING_VERSION,
        retrieval_config_version=RETRIEVAL_VERSION,
    )
    reranker = SelfHostedBgeReranker.from_environment(
        configuration_version=RERANKER_VERSION,
    )
    provider = DashScopeEmbeddingProvider.from_environment(
        configuration_version=EMBEDDING_VERSION,
        expected_dimension=1024,
        request_timeout_seconds=30.0,
    )
    try:
        seeded = await provision_and_seed(
            client=admin_client,
            corpus=corpus,
            config=collection_config,
            embedder=_SeedEmbedder(provider, EMBEDDING_VERSION),
        )
        reader = MilvusHybridReader(
            account=MilvusServiceAccount.RETRIEVAL_SERVICE,
            client=retrieval_client,
            embedder=_QueryEmbedder(provider),
        )
        candidate = MilvusGoldSetCandidateAdapter(
            reader=reader,
            corpus=corpus,
            collection_name=args.collection,
            embedding_config_version=EMBEDDING_VERSION,
            retrieval_config_version=RETRIEVAL_VERSION,
            request_for=default_synthetic_request,
            filter_for=_filter_for,
            reranker=reranker,
            reranker_config_version=RERANKER_VERSION,
        )
        report = await RetrievalEvaluationRunner(
            providers={"milvus_candidate": candidate},
            signer=_Signer(),
            approved_candidate_ref=args.approved_candidate_ref,
        ).run(
            provider="milvus_candidate",
            dataset=dataset,
            configuration=_configuration(
                protocol.protocol_hash,
                fused_limit=args.fused_limit,
                rerank_limit=args.rerank_limit,
                reranker_cutoff=args.reranker_cutoff,
            ),
            partitions=partitions,
        )
    finally:
        await provider.aclose()
    output = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return {"seeded_records": seeded, "report": str(output), "activation_eligible": False}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-network", action="store_true")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--protocol", type=Path, default=DEFAULT_PROTOCOL)
    parser.add_argument("--env-file", type=Path, default=PROJECT_ROOT / ".env")
    parser.add_argument("--collection", default=DEFAULT_COLLECTION)
    parser.add_argument("--fused-limit", type=int, default=20)
    parser.add_argument("--rerank-limit", type=int, default=20)
    parser.add_argument("--reranker-cutoff", type=float, default=0.4)
    parser.add_argument(
        "--partition", action="append", choices=[item.value for item in DatasetPartition]
    )
    parser.add_argument("--approved-candidate-ref")
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "artifacts/private/retrieval-goldset-milvus-v2.json",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.confirm_network:
        print(json.dumps({"status": "not_run", "reason_code": "network_confirmation_required"}))
        return 2
    if not args.collection.startswith("eval_retrieval_gold_"):
        print(json.dumps({"status": "not_run", "reason_code": "evaluation_collection_required"}))
        return 2
    try:
        result = asyncio.run(run_trial(args))
    except (OSError, RuntimeError, ValueError) as error:
        print(json.dumps({"status": "not_run", "reason_code": str(error)}))
        return 2
    print(json.dumps({"status": "completed", **result}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
