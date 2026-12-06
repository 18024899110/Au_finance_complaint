"""One-candidate evaluation orchestration using isolated Milvus resources."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from packages.evaluation.retrieval.candidate_isolation import prepare_candidate_isolation
from packages.evaluation.retrieval.candidate_truth_binding import bind_dataset_to_candidate
from packages.evaluation.retrieval.milvus_candidate import MilvusGoldSetCandidateAdapter
from packages.evaluation.retrieval.milvus_candidate_provisioner import (
    CandidateProvisioningClient,
    provision_candidate_collection,
)
from packages.evaluation.retrieval.milvus_seed import EvaluationEmbedder, seed_evaluation_collection
from packages.evaluation.retrieval.runner import (
    ReportSigner,
    RetrievalCandidateInput,
    RetrievalEvaluationRunner,
)
from packages.goldset.protocol import DatasetPartition
from packages.goldset.retrieval.contracts import (
    EvaluatedRetrievalConfiguration,
    RetrievalEvaluationReport,
)
from packages.goldset.retrieval.dataset import RetrievalDataset
from packages.goldset.retrieval.source_windows import SourceWindowBundle
from packages.schemas.retrieval_types import RetrievalDomain, TrustedMilvusFilter

_SEEDED_VARIANTS: set[tuple[str, str]] = set()
_SEED_LOCK = asyncio.Lock()


async def run_candidate(
    *,
    dataset: RetrievalDataset,
    source_windows: SourceWindowBundle,
    configuration: EvaluatedRetrievalConfiguration,
    seed: int,
    partition: str,
    embedding_config_version: str,
    reranker_config_version: str,
    provision_client: CandidateProvisioningClient,
    seed_client: object,
    embedder: EvaluationEmbedder,
    reader: object,
    signer: ReportSigner,
    request_for: Callable[[RetrievalCandidateInput], object],
    filter_for: Callable[[RetrievalCandidateInput, RetrievalDomain], TrustedMilvusFilter],
    reranker: object | None = None,
    collection_preprovisioned: bool = False,
) -> RetrievalEvaluationReport:
    """Run one non-holdout candidate after binding truth to generated chunk IDs."""
    if not embedding_config_version.strip():
        raise ValueError("embedding_config_version_required")
    if not reranker_config_version.strip():
        raise ValueError("reranker_config_version_required")
    prepared = prepare_candidate_isolation(
        bundle=source_windows,
        configuration=configuration,
        seed=seed,
        partition=partition,
        embedding_config_version=embedding_config_version,
        retrieval_config_version=configuration.candidate_id,
    )
    if collection_preprovisioned:
        if not provision_client.has_collection(prepared.collection.collection_name):
            raise RuntimeError("candidate_collection_must_be_preprovisioned")
    else:
        provision_candidate_collection(client=provision_client, config=prepared.collection)
    seed_key = (
        prepared.collection.collection_name,
        prepared.collection.retrieval_config_version,
    )
    if seed_key not in _SEEDED_VARIANTS:
        async with _SEED_LOCK:
            if seed_key not in _SEEDED_VARIANTS:
                await seed_evaluation_collection(
                    client=seed_client, corpus=prepared.corpus, config=prepared.collection, embedder=embedder  # type: ignore[arg-type]
                )
                _SEEDED_VARIANTS.add(seed_key)
    bound_dataset = bind_dataset_to_candidate(dataset, bundle=source_windows, corpus=prepared.corpus)
    adapter = MilvusGoldSetCandidateAdapter(
        reader=reader,  # type: ignore[arg-type]
        corpus=prepared.corpus,
        collection_name=prepared.collection.collection_name,
        embedding_config_version=prepared.collection.embedding_config_version,
        retrieval_config_version=prepared.collection.retrieval_config_version,
        request_for=request_for,  # type: ignore[arg-type]
        filter_for=filter_for,
        reranker=reranker,  # type: ignore[arg-type]
        reranker_config_version=reranker_config_version,
    )
    return await RetrievalEvaluationRunner(
        providers={"milvus_candidate": adapter}, signer=signer
    ).run(
        provider="milvus_candidate",
        dataset=bound_dataset,
        configuration=configuration,
        partitions=frozenset({DatasetPartition(partition)}),
    )
