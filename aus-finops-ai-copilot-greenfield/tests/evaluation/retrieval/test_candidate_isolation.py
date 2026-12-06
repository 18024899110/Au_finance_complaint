from pathlib import Path

from packages.evaluation.retrieval.candidate_isolation import (
    isolated_collection_name,
    prepare_candidate_isolation,
)
from packages.goldset.retrieval.contracts import EvaluatedRetrievalConfiguration
from packages.goldset.retrieval.source_windows import load_source_windows

ROOT = Path(__file__).resolve().parents[3]


def _configuration() -> EvaluatedRetrievalConfiguration:
    return EvaluatedRetrievalConfiguration(
        candidate_id="retrieval-param-test",
        embedding_provider="test",
        embedding_model_id="test",
        embedding_dimension=4,
        reranker_provider="self_hosted",
        reranker_model_id="test",
        child_chunk_size=256,
        parent_chunk_size=1024,
        overlap=32,
        dense_limit=20,
        bm25_limit=20,
        fused_limit=20,
        rrf_k=60,
        rerank_limit=10,
        hnsw_parameters={"M": 32, "efConstruction": 200, "efSearch": 128},
        bm25_parameters={"drop_ratio_build": 0.2},
        reranker_cutoff=0.4,
        neighbor_limit_per_side=1,
        context_token_limit=4096,
        batch_size=16,
        timeout_ms=30000,
        experiment_protocol_ref={
            "artifact_id": "protocol",
            "content_hash": "0" * 64,
            "location": "test",
        },
        configuration_hash="0" * 64,
    )


def test_collection_name_is_deterministic_and_evaluation_only() -> None:
    name = isolated_collection_name("candidate", 101, "development")
    assert name == isolated_collection_name("candidate", 101, "development")
    assert name.startswith("eval_retrieval_gold_v7_")


def test_prepare_candidate_uses_candidate_chunk_values() -> None:
    bundle = load_source_windows(ROOT / "artifacts/goldset/retrieval/v7/context/manifest.json")
    prepared = prepare_candidate_isolation(
        bundle=bundle,
        configuration=_configuration(),
        seed=101,
        partition="development",
        embedding_config_version="test-embedding",
        retrieval_config_version="test-retrieval",
    )
    assert prepared.collection.collection_name.startswith("eval_retrieval_gold_v7_")
    assert prepared.collection.hnsw_m == 32
    assert prepared.collection.hnsw_ef_construction == 200
    assert prepared.corpus.corpus_id.endswith("-1024-256-32")
