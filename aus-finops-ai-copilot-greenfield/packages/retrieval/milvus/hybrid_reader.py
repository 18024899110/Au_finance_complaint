"""Strong-consistency native Milvus hybrid reader for trusted retrieval requests."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any, Protocol
from uuid import UUID

from pymilvus import AnnSearchRequest, RRFRanker  # type: ignore[import-untyped]

from packages.retrieval.milvus_access import (
    MilvusOperation,
    MilvusServiceAccount,
    require_milvus_capability,
)
from packages.schemas.retrieval_types import (
    HybridCandidateRef,
    RetrievalDomain,
    RetrievalExecutionConfig,
    ScoreAvailability,
    ScoreObservation,
    TrustedMilvusFilter,
)


class RetrievalReaderUnavailable(RuntimeError):
    """The request cannot safely be sent to the configured Milvus reader."""


class QueryEmbedder(Protocol):
    """An approved embedder selected by the evaluated configuration."""

    # 1. 输入：调用方传入的 self、query_text、config_version。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 QueryEmbedder 所属的业务约束。
    # 3. 输出：返回签名约定的 Sequence[float]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def embed(self, *, query_text: str, config_version: str) -> Sequence[float]: ...


class NativeHybridMilvusClient(Protocol):
    """The narrow PyMilvus surface used by the retrieval-service identity."""

    # 1. 输入：调用方传入的 self、**kwargs。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 NativeHybridMilvusClient 所属的业务约束。
    # 3. 输出：返回签名约定的 list[list[Mapping[str, object]]]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def hybrid_search(self, **kwargs: Any) -> list[list[Mapping[str, object]]]: ...


_OUTPUT_FIELDS = (
    "entity_id",
    "child_chunk_id",
    "parent_chunk_id",
    "source_id",
    "source_version_id",
    "content_hash",
    "embedding_config_version",
    "retrieval_config_version",
    "experience_id",
    "experience_version_id",
    "authoritative_chunk_id",
)


class MilvusHybridReader:
    """Executes one Dense + built-in BM25 + native RRF request at Strong consistency."""

    # 1. 输入：调用方传入的 self、account、client、embedder。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 MilvusHybridReader 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(
        self,
        *,
        account: MilvusServiceAccount,
        client: NativeHybridMilvusClient,
        embedder: QueryEmbedder,
    ) -> None:
        require_milvus_capability(account, MilvusOperation.SEARCH)
        self._client = client
        self._embedder = embedder

    # 1. 输入：调用方传入的 self、query_text、domain、trusted_filter、config。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 MilvusHybridReader 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[HybridCandidateRef, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def hybrid_search(
        self,
        *,
        query_text: str,
        domain: RetrievalDomain,
        trusted_filter: TrustedMilvusFilter,
        config: RetrievalExecutionConfig,
    ) -> tuple[HybridCandidateRef, ...]:
        collection = config.physical_collections.get(domain)
        if collection is None:
            raise RetrievalReaderUnavailable("collection_not_configured")
        if trusted_filter.domain is not domain:
            raise RetrievalReaderUnavailable("filter_domain_mismatch")
        dense_vector = list(
            await self._embedder.embed(
                query_text=query_text,
                config_version=config.embedding_config_version,
            )
        )
        if not dense_vector:
            raise RetrievalReaderUnavailable("embedding_is_empty")
        response = await asyncio.to_thread(
            self._client.hybrid_search,
            collection_name=collection,
            reqs=[
                AnnSearchRequest(
                    data=[dense_vector],
                    anns_field="dense_vector",
                    param={
                        "metric_type": config.dense_metric_type,
                        "params": config.dense_search_params,
                    },
                    limit=config.dense_limit,
                    expr=trusted_filter.expression,
                ),
                AnnSearchRequest(
                    data=[query_text],
                    anns_field="bm25_sparse_vector",
                    param={"metric_type": "BM25"},
                    limit=config.bm25_limit,
                    expr=trusted_filter.expression,
                ),
            ],
            ranker=RRFRanker(k=config.rrf_k),
            limit=config.fused_limit,
            output_fields=list(_OUTPUT_FIELDS),
            timeout=config.request_timeout_ms / 1000,
            consistency_level="Strong",
        )
        return self._candidates(
            response=response,
            domain=domain,
            physical_collection=collection,
            config=config,
        )

    # 1. 输入：调用方传入的 response、domain、physical_collection、config。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 MilvusHybridReader 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[HybridCandidateRef, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @staticmethod
    def _candidates(
        *,
        response: list[list[Mapping[str, object]]],
        domain: RetrievalDomain,
        physical_collection: str,
        config: RetrievalExecutionConfig,
    ) -> tuple[HybridCandidateRef, ...]:
        if len(response) != 1:
            raise RetrievalReaderUnavailable("unexpected_milvus_result_shape")
        return tuple(
            _candidate_from_result(
                result=result,
                rank=rank,
                domain=domain,
                physical_collection=physical_collection,
                config=config,
            )
            for rank, result in enumerate(response[0], start=1)
        )


# 1. 输入：调用方传入的 result、rank、domain、physical_collection、config。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 HybridCandidateRef；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _candidate_from_result(
    *,
    result: Mapping[str, object],
    rank: int,
    domain: RetrievalDomain,
    physical_collection: str,
    config: RetrievalExecutionConfig,
) -> HybridCandidateRef:
    try:
        return HybridCandidateRef(
            entity_id=_string_field(result, "entity_id"),
            chunk_id=UUID(_string_field(result, "child_chunk_id", fallback="authoritative_chunk_id")),
            parent_chunk_id=UUID(_string_field(result, "parent_chunk_id")),
            source_id=UUID(_string_field(result, "source_id", fallback="experience_id")),
            source_version_id=UUID(
                _string_field(result, "source_version_id", fallback="experience_version_id")
            ),
            content_hash=_string_field(result, "content_hash"),
            domain=domain,
            fused_rank=rank,
            fused_score=ScoreObservation(
                availability=ScoreAvailability.VALUE,
                value=_score_field(result, "distance"),
            ),
            dense_score=ScoreObservation(availability=ScoreAvailability.NOT_EXPOSED),
            bm25_score=ScoreObservation(availability=ScoreAvailability.NOT_EXPOSED),
            physical_collection=physical_collection,
            embedding_config_version=_string_field(result, "embedding_config_version"),
            retrieval_config_version=_string_field(result, "retrieval_config_version"),
        )
    except (TypeError, ValueError) as error:
        raise RetrievalReaderUnavailable("invalid_milvus_candidate") from error


# 1. 输入：调用方传入的 result、name。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _field(result: Mapping[str, object], name: str) -> object:
    if name in result:
        return result[name]
    entity = result.get("entity")
    if isinstance(entity, Mapping) and name in entity:
        return entity[name]
    raise ValueError(f"milvus_candidate_missing_{name}")


# 1. 输入：调用方传入的 result、name、fallback。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _string_field(result: Mapping[str, object], name: str, *, fallback: str | None = None) -> str:
    try:
        value = _field(result, name)
    except ValueError:
        if fallback is None:
            raise
        value = _field(result, fallback)
    if not isinstance(value, str) or not value:
        raise ValueError(f"milvus_candidate_invalid_{name}")
    return value


# 1. 输入：调用方传入的 result、name。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _score_field(result: Mapping[str, object], name: str) -> float:
    value = _field(result, name)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"milvus_candidate_invalid_{name}")
    return float(value)
