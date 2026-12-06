from datetime import date
from typing import Any
from uuid import uuid4

import pytest

from packages.retrieval.filters import build_trusted_milvus_filter
from packages.retrieval.milvus.hybrid_reader import MilvusHybridReader, RetrievalReaderUnavailable
from packages.retrieval.milvus_access import MilvusServiceAccount
from packages.schemas.retrieval_types import (
    PolicyIssueQuery,
    RetrievalDomain,
    RetrievalExecutionConfig,
    TrustedRetrievalScope,
)


class _Embedder:
    async def embed(self, *, query_text: str, config_version: str) -> list[float]:
        assert query_text == "policy applicability"
        assert config_version == "embedding-eval-v1"
        return [0.25, 0.75]


class _MilvusClient:
    def __init__(self) -> None:
        self.call: dict[str, Any] | None = None

    def hybrid_search(self, **kwargs: Any) -> list[list[dict[str, object]]]:
        self.call = kwargs
        return [
            [
                {
                    "distance": 0.91,
                    "entity_id": "candidate-1",
                    "child_chunk_id": str(_CHUNK_ID),
                    "parent_chunk_id": str(_PARENT_ID),
                    "source_id": str(_SOURCE_ID),
                    "source_version_id": str(_SOURCE_VERSION_ID),
                    "content_hash": "a" * 64,
                    "embedding_config_version": "embedding-eval-v1",
                    "retrieval_config_version": "retrieval-eval-v1",
                }
            ]
        ]


_CHUNK_ID = uuid4()
_PARENT_ID = uuid4()
_SOURCE_ID = uuid4()
_SOURCE_VERSION_ID = uuid4()


def _config() -> RetrievalExecutionConfig:
    return RetrievalExecutionConfig(
        embedding_config_version="embedding-eval-v1",
        retrieval_config_version="retrieval-eval-v1",
        reranker_config_version="reranker-eval-v1",
        schema_version="schema-eval-v1",
        physical_collections={
            RetrievalDomain.CASE_ATTACHMENT: "case_attachment_chunks_eval_v1",
            RetrievalDomain.TENANT_POLICY: "tenant_policy_chunks_eval_v1",
        },
        dense_metric_type="COSINE",
        dense_search_params={"ef": 64},
        dense_limit=12,
        bm25_limit=13,
        fused_limit=8,
        rrf_k=42,
        rerank_limit=6,
        reranker_cutoff=0.3,
        request_timeout_ms=5000,
        context_token_limit=1000,
    )


def _scope(*domains: RetrievalDomain) -> TrustedRetrievalScope:
    return TrustedRetrievalScope(
        tenant_id=uuid4(),
        case_id=uuid4(),
        run_id=uuid4(),
        turn_id=uuid4(),
        actor_id=uuid4(),
        agent_name="policy_agent",
        tool_name="retrieve_policy",
        allowed_domains=frozenset(domains),
        authorization_policy_version="rbac-test-v1",
    )


def _policy_query() -> PolicyIssueQuery:
    return PolicyIssueQuery(
        issue_id=uuid4(),
        query_text="policy applicability",
        product_area="credit_cards",
        jurisdiction="AU",
        applicability_date=date(2026, 8, 17),
        attempt_number=1,
    )


@pytest.mark.asyncio
async def test_reader_uses_one_native_dense_bm25_rrf_strong_request_with_scalars_only() -> None:
    client = _MilvusClient()
    scope = _scope(RetrievalDomain.TENANT_POLICY)
    trusted_filter = build_trusted_milvus_filter(
        scope=scope,
        request=_policy_query(),
        domain=RetrievalDomain.TENANT_POLICY,
    )
    reader = MilvusHybridReader(
        account=MilvusServiceAccount.RETRIEVAL_SERVICE,
        client=client,
        embedder=_Embedder(),
    )

    candidates = await reader.hybrid_search(
        query_text="policy applicability",
        domain=RetrievalDomain.TENANT_POLICY,
        trusted_filter=trusted_filter,
        config=_config(),
    )

    assert [candidate.entity_id for candidate in candidates] == ["candidate-1"]
    assert candidates[0].fused_score.value == 0.91
    assert candidates[0].dense_score.availability.value == "not_exposed"
    assert client.call is not None
    assert client.call["collection_name"] == "tenant_policy_chunks_eval_v1"
    assert client.call["limit"] == 8
    assert client.call["consistency_level"] == "Strong"
    assert client.call["timeout"] == 5.0
    assert client.call["ranker"].dict() == {"strategy": "rrf", "params": {"k": 42}}
    assert len(client.call["reqs"]) == 2
    assert client.call["reqs"][0].anns_field == "dense_vector"
    assert client.call["reqs"][0].limit == 12
    assert client.call["reqs"][1].anns_field == "bm25_sparse_vector"
    assert client.call["reqs"][1].limit == 13
    assert all(request.expr == trusted_filter.expression for request in client.call["reqs"])
    assert "search_text" not in client.call["output_fields"]


@pytest.mark.asyncio
async def test_reader_rejects_filter_domain_mismatch_and_absent_collection() -> None:
    scope = _scope(RetrievalDomain.TENANT_POLICY)
    trusted_filter = build_trusted_milvus_filter(
        scope=scope,
        request=_policy_query(),
        domain=RetrievalDomain.TENANT_POLICY,
    )
    reader = MilvusHybridReader(
        account=MilvusServiceAccount.RETRIEVAL_SERVICE,
        client=_MilvusClient(),
        embedder=_Embedder(),
    )

    with pytest.raises(RetrievalReaderUnavailable, match="filter_domain_mismatch"):
        await reader.hybrid_search(
            query_text="policy applicability",
            domain=RetrievalDomain.CASE_ATTACHMENT,
            trusted_filter=trusted_filter,
            config=_config(),
        )

    with pytest.raises(RetrievalReaderUnavailable, match="collection_not_configured"):
        await reader.hybrid_search(
            query_text="policy applicability",
            domain=RetrievalDomain.OFFICIAL_POLICY,
            trusted_filter=trusted_filter,
            config=_config(),
        )


def test_only_the_retrieval_service_account_can_construct_a_reader() -> None:
    with pytest.raises(PermissionError):
        MilvusHybridReader(
            account=MilvusServiceAccount.INDEX_WORKER,
            client=_MilvusClient(),
            embedder=_Embedder(),
        )
