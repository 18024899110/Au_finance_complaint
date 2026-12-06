from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packages.evaluation.retrieval.milvus_seed import (
    EvaluationCollectionConfig,
    EvaluationMilvusSafetyError,
    build_evaluation_schema,
    provision_evaluation_collection,
    seed_evaluation_collection,
)
from packages.goldset.retrieval.corpus import load_corpus

ROOT = Path(__file__).resolve().parents[3]


class _Client:
    def __init__(self) -> None:
        self.collections: set[str] = set()
        self.created: list[dict[str, Any]] = []
        self.rows: list[dict[str, object]] = []
        self.flushed = False
        self.loaded = False

    def has_collection(self, collection_name: str) -> bool:
        return collection_name in self.collections

    def create_collection(self, **kwargs: Any) -> None:
        self.collections.add(kwargs["collection_name"])
        self.created.append(kwargs)

    def upsert(self, **kwargs: Any) -> None:
        self.rows = list(kwargs["data"])

    def flush(self, **kwargs: Any) -> None:
        self.flushed = True

    def load_collection(self, **kwargs: Any) -> None:
        self.loaded = True


class _Embedder:
    async def embed(self, *, text: str) -> tuple[float, ...]:
        return (float(len(text)), 1.0, 0.0, 0.0)


def _config() -> EvaluationCollectionConfig:
    return EvaluationCollectionConfig(
        collection_name="eval_retrieval_gold_v2",
        dense_dimension=4,
        hnsw_m=8,
        hnsw_ef_construction=64,
        sparse_drop_ratio_build=0.2,
        embedding_config_version="evaluation-embed-v1",
        retrieval_config_version="evaluation-retrieval-v1",
    )


def _corpus():
    return load_corpus(ROOT / "artifacts/goldset/retrieval/v2/corpus-manifest.json")


def test_schema_is_explicit_and_has_dense_bm25_fields() -> None:
    schema = build_evaluation_schema(_config())
    assert schema.enable_dynamic_field is False
    assert next(field for field in schema.fields if field.name == "search_text").params["enable_analyzer"] is True
    assert {field.name for field in schema.fields} >= {
        "entity_id",
        "content_hash",
        "search_text",
        "dense_vector",
        "bm25_sparse_vector",
        "lifecycle_status",
        "embedding_config_version",
        "retrieval_config_version",
        "experience_id",
        "experience_version_id",
        "authoritative_chunk_id",
    }
    assert len(schema.functions) == 1


def test_provision_requires_evaluation_prefix_and_is_idempotent() -> None:
    client = _Client()
    assert provision_evaluation_collection(client=client, config=_config()) is True
    assert provision_evaluation_collection(client=client, config=_config()) is False
    assert len(client.created) == 1
    with pytest.raises(EvaluationMilvusSafetyError, match="collection_name"):
        EvaluationCollectionConfig(
            collection_name="tenant_policy_chunks_prod_v1",
            dense_dimension=4,
            hnsw_m=8,
            hnsw_ef_construction=64,
            sparse_drop_ratio_build=0.2,
            embedding_config_version="evaluation-embed-v1",
            retrieval_config_version="evaluation-retrieval-v1",
        )


@pytest.mark.asyncio
async def test_seed_upserts_only_synthetic_records_and_loads_collection() -> None:
    client = _Client()
    config = _config()
    provision_evaluation_collection(client=client, config=config)
    count = await seed_evaluation_collection(
        client=client, corpus=_corpus(), config=config, embedder=_Embedder()
    )
    assert count == 6
    assert len(client.rows) == 6
    assert {row["entity_id"] for row in client.rows} == {
        "eval-tenant-policy-1",
        "eval-official-policy-2",
        "eval-cross-tenant-3",
        "eval-case-attachment-4",
        "eval-withdrawn-official-5",
        "eval-case-attachment-6",
    }
    assert {row["embedding_config_version"] for row in client.rows} == {"evaluation-embed-v1"}
    assert {row["retrieval_config_version"] for row in client.rows} == {"evaluation-retrieval-v1"}
    assert {row["effective_to"] for row in client.rows} == {0, 20251231, 20261231}
    assert client.flushed and client.loaded


@pytest.mark.asyncio
async def test_seed_fails_closed_when_collection_is_missing() -> None:
    with pytest.raises(EvaluationMilvusSafetyError, match="not_provisioned"):
        await seed_evaluation_collection(
            client=_Client(), corpus=_corpus(), config=_config(), embedder=_Embedder()
        )


def test_configuration_versions_are_required() -> None:
    with pytest.raises(EvaluationMilvusSafetyError, match="configuration_version"):
        EvaluationCollectionConfig(
            collection_name="eval_retrieval_gold_v2",
            dense_dimension=4,
            hnsw_m=8,
            hnsw_ef_construction=64,
            sparse_drop_ratio_build=0.2,
            embedding_config_version="",
            retrieval_config_version="evaluation-retrieval-v1",
        )


@pytest.mark.asyncio
async def test_shared_v7_collection_keys_rows_by_retrieval_variant() -> None:
    client = _Client()
    config = EvaluationCollectionConfig(
        collection_name="eval_retrieval_gold_v7_shared",
        dense_dimension=4,
        hnsw_m=8,
        hnsw_ef_construction=64,
        sparse_drop_ratio_build=0.2,
        embedding_config_version="evaluation-embed-v1",
        retrieval_config_version="index-variant-v2-a",
    )
    provision_evaluation_collection(client=client, config=config)
    await seed_evaluation_collection(client=client, corpus=_corpus(), config=config, embedder=_Embedder())
    assert all(row["entity_id"].startswith("index-variant-v2-a:") for row in client.rows)
