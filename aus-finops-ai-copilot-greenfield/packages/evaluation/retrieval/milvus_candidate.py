"""Evaluation-only adapter from Milvus candidates to the Gold Set runner."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Protocol
from uuid import UUID

from packages.evaluation.retrieval.authority import (
    AuthorityCandidateRejected,
    AuthorityRequest,
    CandidateReference,
    EvaluationAuthorityProjection,
)
from packages.evaluation.retrieval.candidate_isolation import index_variant_key
from packages.evaluation.retrieval.runner import (
    RetrievalCandidateInput,
    RetrievalCandidateResult,
)
from packages.goldset.retrieval.contracts import EvaluatedRetrievalConfiguration
from packages.goldset.retrieval.corpus import RetrievalCorpus
from packages.retrieval.reranker import RerankCandidate, RerankerProviderUnavailable, RerankScore
from packages.schemas.retrieval_types import (
    HybridCandidateRef,
    RetrievalDomain,
    RetrievalExecutionConfig,
    TrustedMilvusFilter,
)


class EvaluationMilvusReader(Protocol):
    async def hybrid_search(
        self,
        *,
        query_text: str,
        domain: RetrievalDomain,
        trusted_filter: TrustedMilvusFilter,
        config: RetrievalExecutionConfig,
    ) -> tuple[HybridCandidateRef, ...]: ...


class EvaluationReranker(Protocol):
    async def rerank(
        self,
        *,
        query_text: str,
        candidates: tuple[RerankCandidate, ...],
        config_version: str,
        max_candidates: int,
        batch_size: int,
        timeout_seconds: float,
    ) -> tuple[RerankScore, ...]: ...


class MilvusGoldSetCandidateAdapter:
    """Run one isolated Collection search and discard candidates failing authority checks."""

    def __init__(
        self,
        *,
        reader: EvaluationMilvusReader,
        corpus: RetrievalCorpus,
        collection_name: str,
        embedding_config_version: str,
        retrieval_config_version: str,
        request_for: Callable[[RetrievalCandidateInput], AuthorityRequest],
        filter_for: Callable[[RetrievalCandidateInput, RetrievalDomain], TrustedMilvusFilter],
        reranker: EvaluationReranker | None = None,
        reranker_config_version: str | None = None,
    ) -> None:
        if not collection_name.startswith("eval_retrieval_gold_"):
            raise ValueError("evaluation adapter requires an isolated Collection")
        self._reader = reader
        self._authority = EvaluationAuthorityProjection(corpus)
        self._collection_name = collection_name
        self._embedding_config_version = embedding_config_version
        self._retrieval_config_version = retrieval_config_version
        self._request_for = request_for
        self._filter_for = filter_for
        self._reranker = reranker
        self._reranker_config_version = reranker_config_version
        self._records = corpus.by_chunk_id()

    async def search(
        self,
        *,
        input: RetrievalCandidateInput,
        configuration: EvaluatedRetrievalConfiguration,
    ) -> RetrievalCandidateResult:
        domain = RetrievalDomain(input.domain)
        request = self._request_for(input)
        trusted_filter = self._filter_for(input, domain)
        trusted_filter = trusted_filter.model_copy(
            update={
                "expression": f'{trusted_filter.expression} && retrieval_config_version == "{index_variant_key(configuration)}"'
            }
        )
        candidates = await self._reader.hybrid_search(
            query_text=input.query_text,
            domain=domain,
            trusted_filter=trusted_filter,
            config=self._execution_config(configuration, domain),
        )
        accepted: list[HybridCandidateRef] = []
        failures: list[str] = []
        for candidate in candidates:
            try:
                self._authority.validate(
                    candidate=CandidateReference(
                        child_chunk_id=candidate.chunk_id,
                        source_version_id=candidate.source_version_id,
                        content_hash=candidate.content_hash,
                        domain=candidate.domain,
                    ),
                    request=request,
                )
            except AuthorityCandidateRejected as error:
                failures.append(str(error))
                continue
            accepted.append(candidate)
        selected = await self._rerank(
            input=input,
            configuration=configuration,
            candidates=tuple(accepted),
        )
        return RetrievalCandidateResult(
            selected_chunk_ids=tuple(str(candidate.chunk_id) for candidate in selected),
            source_version_ids=tuple(str(candidate.source_version_id) for candidate in selected),
            coverage_labels=tuple(
                sorted(
                    label
                    for candidate in selected
                    for label in self._records[candidate.chunk_id].coverage_labels
                )
            ),
            no_answer=not selected,
            hard_security_failures=tuple(sorted(set(failures))),
        )

    async def _rerank(
        self,
        *,
        input: RetrievalCandidateInput,
        configuration: EvaluatedRetrievalConfiguration,
        candidates: tuple[HybridCandidateRef, ...],
    ) -> tuple[HybridCandidateRef, ...]:
        if not candidates:
            return ()
        if self._reranker is None:
            if configuration.reranker_provider == "self_hosted":
                raise RerankerProviderUnavailable("evaluation_reranker_not_configured")
            return candidates
        bounded = candidates[: configuration.rerank_limit]
        rerank_candidates = tuple(
            RerankCandidate(
                candidate_id=str(candidate.chunk_id),
                text=self._records[candidate.chunk_id].canonical_text,
            )
            for candidate in bounded
        )
        scores = await self._reranker.rerank(
            query_text=input.query_text,
            candidates=rerank_candidates,
            config_version=self._reranker_config_version or configuration.reranker_model_id,
            max_candidates=configuration.rerank_limit,
            batch_size=configuration.batch_size,
            timeout_seconds=configuration.timeout_ms / 1000,
        )
        candidate_by_id = {str(candidate.chunk_id): candidate for candidate in bounded}
        if {score.candidate_id for score in scores} != set(candidate_by_id):
            raise RerankerProviderUnavailable("evaluation_reranker_response_invalid")
        return tuple(
            candidate_by_id[score.candidate_id]
            for score in scores
            if score.score >= configuration.reranker_cutoff
        )

    def _execution_config(
        self, configuration: EvaluatedRetrievalConfiguration, domain: RetrievalDomain
    ) -> RetrievalExecutionConfig:
        collections = {member: self._collection_name for member in RetrievalDomain}
        return RetrievalExecutionConfig(
            embedding_config_version=self._embedding_config_version,
            retrieval_config_version=self._retrieval_config_version,
            reranker_config_version=self._reranker_config_version
            or configuration.reranker_model_id,
            schema_version="evaluation-retrieval-gold-v2",
            physical_collections=collections,
            dense_metric_type="COSINE",
            dense_search_params=configuration.hnsw_parameters,
            dense_limit=configuration.dense_limit,
            bm25_limit=configuration.bm25_limit,
            fused_limit=configuration.fused_limit,
            rrf_k=configuration.rrf_k,
            rerank_limit=configuration.rerank_limit,
            reranker_cutoff=configuration.reranker_cutoff,
            request_timeout_ms=configuration.timeout_ms,
            context_token_limit=configuration.context_token_limit,
        )


def default_synthetic_request(input: RetrievalCandidateInput) -> AuthorityRequest:
    """Resolve the fixture's known scope without accepting scope from model output."""
    if input.example_id == "synthetic-capacity-attachment":
        return AuthorityRequest(
            tenant_id=UUID("30000000-0000-0000-0000-000000000001"),
            case_id=UUID("40000000-0000-0000-0000-000000000001"),
            as_of=date(2026, 6, 1),
        )
    if input.domain == RetrievalDomain.OFFICIAL_POLICY.value:
        return AuthorityRequest(tenant_id=None, case_id=None, as_of=date(2026, 6, 1))
    return AuthorityRequest(
        tenant_id=UUID("30000000-0000-0000-0000-000000000001"), case_id=None, as_of=date(2026, 6, 1)
    )
