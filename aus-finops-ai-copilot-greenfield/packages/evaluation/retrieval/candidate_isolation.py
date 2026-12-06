"""Candidate-isolated Milvus preparation for Plan 01 retrieval experiments."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from packages.evaluation.retrieval.milvus_seed import EvaluationCollectionConfig
from packages.evaluation.retrieval.source_window_chunking import candidate_corpus_from_windows
from packages.goldset.retrieval.contracts import EvaluatedRetrievalConfiguration
from packages.goldset.retrieval.corpus import RetrievalCorpus
from packages.goldset.retrieval.source_windows import SourceWindowBundle


@dataclass(frozen=True, slots=True)
class CandidateIsolation:
    configuration: EvaluatedRetrievalConfiguration
    collection: EvaluationCollectionConfig
    corpus: RetrievalCorpus


def prepare_candidate_isolation(
    *,
    bundle: SourceWindowBundle,
    configuration: EvaluatedRetrievalConfiguration,
    seed: int,
    partition: str,
    embedding_config_version: str,
    retrieval_config_version: str,
) -> CandidateIsolation:
    """Prepare only evaluation inputs; callers must explicitly provision Milvus."""
    index_variant = index_variant_key(configuration)
    collection_name = isolated_collection_name(
        index_variant,
        seed,
        partition,
        hnsw_m=int(configuration.hnsw_parameters.get("M", 16)),
        hnsw_ef_construction=int(configuration.hnsw_parameters.get("efConstruction", 100)),
    )
    corpus = candidate_corpus_from_windows(
        bundle,
        parent_max_tokens=configuration.parent_chunk_size,
        child_max_tokens=configuration.child_chunk_size,
        child_overlap_tokens=configuration.overlap,
    )
    return CandidateIsolation(
        configuration=configuration,
        collection=EvaluationCollectionConfig(
            collection_name=collection_name,
            dense_dimension=configuration.embedding_dimension,
            hnsw_m=_int_parameter(configuration, "M", configuration.hnsw_parameters.get("M", 16)),
            hnsw_ef_construction=_int_parameter(
                configuration,
                "efConstruction",
                configuration.hnsw_parameters.get("efConstruction", 100),
            ),
            sparse_drop_ratio_build=float(configuration.bm25_parameters.get("drop_ratio_build", 0.2)),
            embedding_config_version=embedding_config_version,
            retrieval_config_version=index_variant,
        ),
        corpus=corpus,
    )


def isolated_collection_name(
    candidate_id: str,
    seed: int,
    partition: str,
    *,
    hnsw_m: int = 16,
    hnsw_ef_construction: int = 100,
) -> str:
    """Return one shared evaluation collection per HNSW build-parameter family."""
    if seed < 0 or not partition.strip():
        raise ValueError("invalid_evaluation_identity")
    if hnsw_m <= 0 or hnsw_ef_construction <= 0:
        raise ValueError("invalid_hnsw_parameter")
    digest = hashlib.sha256(f"hnsw:{hnsw_m}:{hnsw_ef_construction}".encode()).hexdigest()[:20]
    return f"eval_retrieval_gold_v7_{digest}"


def index_variant_key(configuration: EvaluatedRetrievalConfiguration) -> str:
    """Identify the immutable index inputs shared by many search candidates."""
    payload = {
        "child_chunk_size": configuration.child_chunk_size,
        "parent_chunk_size": configuration.parent_chunk_size,
        "overlap": configuration.overlap,
        "M": configuration.hnsw_parameters.get("M"),
        "efConstruction": configuration.hnsw_parameters.get("efConstruction"),
        "drop_ratio_build": configuration.bm25_parameters.get("drop_ratio_build"),
    }
    # Bump the evaluation index namespace when row-key semantics change so
    # stale rows from an earlier run can never participate in a new sweep.
    return "index-variant-v2-" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]


def _int_parameter(
    configuration: EvaluatedRetrievalConfiguration, name: str, value: object
) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"invalid_hnsw_parameter:{name}")
    return value
