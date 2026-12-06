from __future__ import annotations

from pathlib import Path
from uuid import UUID

import pytest

from packages.evaluation.retrieval.milvus_candidate import (
    MilvusGoldSetCandidateAdapter,
    default_synthetic_request,
)
from packages.evaluation.retrieval.runner import RetrievalCandidateInput
from packages.goldset.documents.contracts import EvaluationArtifactRef
from packages.goldset.retrieval.contracts import EvaluatedRetrievalConfiguration
from packages.goldset.retrieval.corpus import load_corpus
from packages.retrieval.reranker import RerankCandidate, RerankScore
from packages.schemas.retrieval_types import (
    HybridCandidateRef,
    RetrievalDomain,
    ScoreAvailability,
    ScoreObservation,
    TrustedFilterSummary,
    TrustedMilvusFilter,
)

ROOT = Path(__file__).resolve().parents[3]


class _Reader:
    def __init__(self, candidates: tuple[HybridCandidateRef, ...]) -> None:
        self.candidates = candidates

    async def hybrid_search(self, **kwargs):  # type: ignore[no-untyped-def]
        return self.candidates


class _Reranker:
    def __init__(self, scores: tuple[float, ...]) -> None:
        self.scores = scores
        self.calls: list[tuple[str, tuple[RerankCandidate, ...], str]] = []

    async def rerank(self, **kwargs):  # type: ignore[no-untyped-def]
        candidates = kwargs["candidates"]
        self.calls.append((kwargs["query_text"], candidates, kwargs["config_version"]))
        return tuple(
            RerankScore(candidate_id=candidate.candidate_id, score=score, rank=index)
            for index, (candidate, score) in enumerate(
                zip(candidates, self.scores, strict=True), start=1
            )
        )


def _candidate(
    chunk: int,
    source_version: int,
    content_hash: str,
    domain: RetrievalDomain = RetrievalDomain.TENANT_POLICY,
) -> HybridCandidateRef:
    chunk_id = UUID(f"00000000-0000-0000-0000-0000000000{chunk:02d}")
    source_version_id = UUID(f"00000000-0000-0000-0000-0000000001{source_version - 100:02d}")
    return HybridCandidateRef(
        entity_id=f"eval-{chunk}",
        chunk_id=chunk_id,
        parent_chunk_id=UUID(f"10000000-0000-0000-0000-0000000000{chunk:02d}"),
        source_id=UUID(f"20000000-0000-0000-0000-0000000000{chunk:02d}"),
        source_version_id=source_version_id,
        content_hash=content_hash,
        domain=domain,
        fused_rank=1,
        fused_score=ScoreObservation(availability=ScoreAvailability.VALUE, value=0.9),
        dense_score=ScoreObservation(availability=ScoreAvailability.NOT_EXPOSED),
        bm25_score=ScoreObservation(availability=ScoreAvailability.NOT_EXPOSED),
        physical_collection="eval_retrieval_gold_v2",
        embedding_config_version="embed-v1",
        retrieval_config_version="retrieve-v1",
    )


def _configuration() -> EvaluatedRetrievalConfiguration:
    return EvaluatedRetrievalConfiguration(
        candidate_id="candidate-v1",
        embedding_provider="synthetic",
        embedding_model_id="synthetic",
        embedding_dimension=4,
        reranker_provider="synthetic",
        reranker_model_id="rerank-v1",
        child_chunk_size=100,
        parent_chunk_size=400,
        overlap=10,
        dense_limit=10,
        bm25_limit=10,
        fused_limit=10,
        rrf_k=60,
        rerank_limit=10,
        hnsw_parameters={"M": 8, "ef": 64},
        bm25_parameters={"drop_ratio_build": 0.2},
        reranker_cutoff=0.1,
        neighbor_limit_per_side=1,
        context_token_limit=1000,
        batch_size=1,
        timeout_ms=1000,
        experiment_protocol_ref=EvaluationArtifactRef(
            artifact_id="protocol", content_hash="a" * 64, location="protocol.json"
        ),
        configuration_hash="b" * 64,
    )


def _filter(input: RetrievalCandidateInput, domain: RetrievalDomain) -> TrustedMilvusFilter:
    return TrustedMilvusFilter(
        domain=domain,
        expression='domain == "tenant_policy"',
        summary=TrustedFilterSummary(
            domain=domain,
            tenant_id=None,
            case_id=None,
            product_area=None,
            jurisdiction=None,
            applicability_date=None,
        ),
    )


@pytest.mark.asyncio
async def test_adapter_validates_candidates_before_returning_them() -> None:
    corpus = load_corpus(ROOT / "artifacts/goldset/retrieval/v2/corpus-manifest.json")
    reader = _Reader(
        (
            _candidate(1, 101, "1" * 64),
            _candidate(3, 103, "3" * 64),
        )
    )
    adapter = MilvusGoldSetCandidateAdapter(
        reader=reader,
        corpus=corpus,
        collection_name="eval_retrieval_gold_v2",
        embedding_config_version="embed-v1",
        retrieval_config_version="retrieve-v1",
        request_for=default_synthetic_request,
        filter_for=_filter,
    )
    result = await adapter.search(
        input=RetrievalCandidateInput(
            example_id="synthetic-development-policy", query_text="fee", domain="tenant_policy"
        ),
        configuration=_configuration(),
    )
    assert result.selected_chunk_ids == ("00000000-0000-0000-0000-000000000001",)
    assert result.no_answer is False
    assert "candidate_not_approved_and_active" in result.hard_security_failures


@pytest.mark.asyncio
async def test_adapter_authorizes_before_reranking_and_applies_cutoff() -> None:
    corpus = load_corpus(ROOT / "artifacts/goldset/retrieval/v2/corpus-manifest.json")
    reranker = _Reranker((0.2, 0.9))
    adapter = MilvusGoldSetCandidateAdapter(
        reader=_Reader(
            (
                _candidate(4, 104, "4" * 64, RetrievalDomain.CASE_ATTACHMENT),
                _candidate(6, 104, "6" * 64, RetrievalDomain.CASE_ATTACHMENT),
            )
        ),
        corpus=corpus,
        collection_name="eval_retrieval_gold_v2",
        embedding_config_version="embed-v1",
        retrieval_config_version="retrieve-v1",
        request_for=default_synthetic_request,
        filter_for=_filter,
        reranker=reranker,
        reranker_config_version="rerank-config-v1",
    )
    result = await adapter.search(
        input=RetrievalCandidateInput(
            example_id="synthetic-capacity-attachment",
            query_text="amount",
            domain="case_attachment",
        ),
        configuration=_configuration().model_copy(update={"reranker_cutoff": 0.5}),
    )
    assert result.selected_chunk_ids == ("00000000-0000-0000-0000-000000000006",)
    assert reranker.calls[0][2] == "rerank-config-v1"
    assert tuple(candidate.candidate_id for candidate in reranker.calls[0][1]) == (
        "00000000-0000-0000-0000-000000000004",
        "00000000-0000-0000-0000-000000000006",
    )


@pytest.mark.asyncio
async def test_adapter_rejects_incomplete_reranker_response() -> None:
    corpus = load_corpus(ROOT / "artifacts/goldset/retrieval/v2/corpus-manifest.json")

    class _IncompleteReranker(_Reranker):
        async def rerank(self, **kwargs):  # type: ignore[no-untyped-def]
            del kwargs
            return (RerankScore(candidate_id="unknown", score=1.0, rank=1),)

    adapter = MilvusGoldSetCandidateAdapter(
        reader=_Reader((_candidate(1, 101, "1" * 64),)),
        corpus=corpus,
        collection_name="eval_retrieval_gold_v2",
        embedding_config_version="embed-v1",
        retrieval_config_version="retrieve-v1",
        request_for=default_synthetic_request,
        filter_for=_filter,
        reranker=_IncompleteReranker(()),
    )
    with pytest.raises(RuntimeError, match="evaluation_reranker_response_invalid"):
        await adapter.search(
            input=RetrievalCandidateInput(
                example_id="synthetic-development-policy", query_text="fee", domain="tenant_policy"
            ),
            configuration=_configuration(),
        )


@pytest.mark.asyncio
async def test_empty_authorized_candidates_are_a_no_answer_without_reranker() -> None:
    corpus = load_corpus(ROOT / "artifacts/goldset/retrieval/v2/corpus-manifest.json")
    adapter = MilvusGoldSetCandidateAdapter(
        reader=_Reader(()),
        corpus=corpus,
        collection_name="eval_retrieval_gold_v2",
        embedding_config_version="embed-v1",
        retrieval_config_version="retrieve-v1",
        request_for=default_synthetic_request,
        filter_for=_filter,
    )
    result = await adapter.search(
        input=RetrievalCandidateInput(
            example_id="synthetic-development-policy", query_text="fee", domain="tenant_policy"
        ),
        configuration=_configuration().model_copy(update={"reranker_provider": "self_hosted"}),
    )
    assert result.no_answer is True


def test_adapter_rejects_non_evaluation_collection() -> None:
    with pytest.raises(ValueError, match="isolated"):
        MilvusGoldSetCandidateAdapter(
            reader=_Reader(()),
            corpus=load_corpus(ROOT / "artifacts/goldset/retrieval/v2/corpus-manifest.json"),
            collection_name="tenant_policy_chunks_v1",
            embedding_config_version="embed-v1",
            retrieval_config_version="retrieve-v1",
            request_for=default_synthetic_request,
            filter_for=_filter,
        )
