"""Isolated Milvus provisioning and seeding for retrieval Gold Set runs."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from pymilvus import DataType, Function, FunctionType, MilvusClient  # type: ignore[import-untyped]

from packages.goldset.retrieval.corpus import RetrievalCorpus, RetrievalCorpusRecord


class EvaluationMilvusSafetyError(ValueError):
    """The requested operation is outside the evaluation-only Milvus boundary."""


class EvaluationEmbedder(Protocol):
    async def embed(self, *, text: str) -> Sequence[float]: ...


class EvaluationMilvusClient(Protocol):
    def has_collection(self, collection_name: str) -> bool: ...

    def create_collection(self, **kwargs: Any) -> Any: ...

    def upsert(self, **kwargs: Any) -> Any: ...

    def flush(self, **kwargs: Any) -> Any: ...

    def load_collection(self, **kwargs: Any) -> Any: ...


@dataclass(frozen=True, slots=True)
class EvaluationCollectionConfig:
    """All index parameters are explicit so experiments remain reproducible."""

    collection_name: str
    dense_dimension: int
    hnsw_m: int
    hnsw_ef_construction: int
    sparse_drop_ratio_build: float
    embedding_config_version: str
    retrieval_config_version: str
    varchar_max_length: int = 16384

    def __post_init__(self) -> None:
        if not self.collection_name.startswith("eval_retrieval_gold_"):
            raise EvaluationMilvusSafetyError("evaluation_collection_name_required")
        if any(value <= 0 for value in (self.dense_dimension, self.hnsw_m, self.hnsw_ef_construction)):
            raise EvaluationMilvusSafetyError("evaluation_index_parameter_invalid")
        if not 0 <= self.sparse_drop_ratio_build < 1:
            raise EvaluationMilvusSafetyError("evaluation_sparse_drop_ratio_invalid")
        if self.varchar_max_length <= 0:
            raise EvaluationMilvusSafetyError("evaluation_varchar_length_invalid")
        if not self.embedding_config_version or not self.retrieval_config_version:
            raise EvaluationMilvusSafetyError("evaluation_configuration_version_required")


def build_evaluation_schema(config: EvaluationCollectionConfig) -> Any:
    """Build a non-dynamic schema with no production Alias metadata."""
    schema = MilvusClient.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field("entity_id", DataType.VARCHAR, max_length=128, is_primary=True)
    for name in (
        "child_chunk_id",
        "parent_chunk_id",
        "source_id",
        "source_version_id",
        "content_hash",
        "domain",
        "tenant_id",
        "case_id",
        "approval_status",
        "activation_status",
        "index_visibility",
        "lifecycle_status",
        "embedding_config_version",
        "retrieval_config_version",
        "experience_id",
        "experience_version_id",
        "authoritative_chunk_id",
    ):
        schema.add_field(name, DataType.VARCHAR, max_length=128, nullable=True)
    schema.add_field("effective_from", DataType.INT64)
    schema.add_field("effective_to", DataType.INT64)
    schema.add_field(
        "search_text",
        DataType.VARCHAR,
        max_length=config.varchar_max_length,
        enable_analyzer=True,
    )
    schema.add_field("dense_vector", DataType.FLOAT_VECTOR, dim=config.dense_dimension)
    schema.add_field("bm25_sparse_vector", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_function(
        Function(
            name="evaluation_bm25",
            function_type=FunctionType.BM25,
            input_field_names="search_text",
            output_field_names="bm25_sparse_vector",
        )
    )
    return schema


def build_evaluation_index_params(config: EvaluationCollectionConfig) -> Any:
    params = MilvusClient.prepare_index_params()
    params.add_index(
        field_name="dense_vector",
        index_type="HNSW",
        metric_type="COSINE",
        params={"M": config.hnsw_m, "efConstruction": config.hnsw_ef_construction},
    )
    params.add_index(
        field_name="bm25_sparse_vector",
        index_type="SPARSE_INVERTED_INDEX",
        metric_type="BM25",
        params={"drop_ratio_build": config.sparse_drop_ratio_build},
    )
    return params


def provision_evaluation_collection(
    *, client: EvaluationMilvusClient, config: EvaluationCollectionConfig
) -> bool:
    """Create one isolated physical collection; never create or switch an Alias."""
    if client.has_collection(config.collection_name):
        return False
    client.create_collection(
        collection_name=config.collection_name,
        schema=build_evaluation_schema(config),
        index_params=build_evaluation_index_params(config),
    )
    return True


async def seed_evaluation_collection(
    *,
    client: EvaluationMilvusClient,
    corpus: RetrievalCorpus,
    config: EvaluationCollectionConfig,
    embedder: EvaluationEmbedder,
) -> int:
    """Embed synthetic authority records and idempotently upsert them by entity_id."""
    if not client.has_collection(config.collection_name):
        raise EvaluationMilvusSafetyError("evaluation_collection_not_provisioned")
    semaphore = asyncio.Semaphore(4)

    async def embed_record(record: RetrievalCorpusRecord) -> dict[str, object]:
        async with semaphore:
            for attempt in range(3):
                try:
                    vector = tuple(float(value) for value in await embedder.embed(text=record.search_text))
                    break
                except Exception:
                    if attempt == 2:
                        raise
                    await asyncio.sleep(2**attempt)
        if len(vector) != config.dense_dimension:
            raise EvaluationMilvusSafetyError("evaluation_embedding_dimension_mismatch")
        return _row(record, vector, config)

    rows = list(await asyncio.gather(*(embed_record(record) for record in corpus.records)))
    if rows:
        client.upsert(collection_name=config.collection_name, data=rows)
        client.flush(collection_name=config.collection_name)
        client.load_collection(collection_name=config.collection_name)
    return len(rows)


def _row(
    record: RetrievalCorpusRecord,
    vector: Sequence[float],
    config: EvaluationCollectionConfig,
) -> dict[str, object]:
    return {
        # v7 uses shared Collections for multiple immutable chunking variants;
        # include the variant in the primary key so one variant cannot upsert
        # over another when their generated chunk IDs happen to match.
        "entity_id": (
            f"{config.retrieval_config_version}:{record.entity_id}"[:128]
            if config.collection_name.startswith("eval_retrieval_gold_v7_")
            else record.entity_id
        ),
        "child_chunk_id": str(record.child_chunk_id),
        "parent_chunk_id": str(record.parent_chunk_id),
        "source_id": str(record.source_id),
        "source_version_id": str(record.source_version_id),
        "content_hash": record.content_hash,
        "domain": record.domain.value,
        "tenant_id": str(record.tenant_id) if record.tenant_id else None,
        "case_id": str(record.case_id) if record.case_id else None,
        "approval_status": record.approval_status,
        "activation_status": record.activation_status,
        "index_visibility": record.index_visibility,
        "lifecycle_status": record.lifecycle_status,
        "embedding_config_version": config.embedding_config_version,
        "retrieval_config_version": config.retrieval_config_version,
        "experience_id": None,
        "experience_version_id": None,
        "authoritative_chunk_id": None,
        "effective_from": int(record.effective_from.replace("-", "")),
        "effective_to": int(record.effective_to.replace("-", "")) if record.effective_to else 0,
        "search_text": record.search_text,
        "dense_vector": list(vector),
    }


async def provision_and_seed(
    *,
    client: EvaluationMilvusClient,
    corpus: RetrievalCorpus,
    config: EvaluationCollectionConfig,
    embedder: EvaluationEmbedder,
) -> int:
    provision_evaluation_collection(client=client, config=config)
    return await seed_evaluation_collection(
        client=client, corpus=corpus, config=config, embedder=embedder
    )


def run_seed_sync(
    *,
    client: EvaluationMilvusClient,
    corpus: RetrievalCorpus,
    config: EvaluationCollectionConfig,
    embedder: EvaluationEmbedder,
) -> int:
    return asyncio.run(
        provision_and_seed(client=client, corpus=corpus, config=config, embedder=embedder)
    )
