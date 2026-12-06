"""Milvus-only reader contract for tenant-deidentified experience candidates."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class ExperienceMilvusCandidate:
    """Metadata returned by Milvus before PostgreSQL authority validation."""

    entity_id: str
    tenant_id: UUID
    chunk_id: UUID
    parent_chunk_id: UUID
    experience_id: UUID
    version_id: UUID
    content_hash: str
    physical_collection: str
    embedding_config_version: str
    retrieval_config_version: str
    rank: int


class ExperienceRetriever(Protocol):
    """A narrow, Strong-consistency hybrid-search port.

    Implementations must query only the active ``tenant_experience_chunks`` alias using native
    Dense/BM25/RRF. The SQL service never supplies a caller-selected collection or filter.
    """

    # 1. 输入：调用方传入的 self、tenant_id、canonical_query、physical_collection、embedding_config_version、retrieval_config_version。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ExperienceRetriever 所属的业务约束。
    # 3. 输出：返回签名约定的 Sequence[ExperienceMilvusCandidate]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def search(
        self,
        *,
        tenant_id: UUID,
        canonical_query: str,
        physical_collection: str,
        embedding_config_version: str,
        retrieval_config_version: str,
    ) -> Sequence[ExperienceMilvusCandidate]: ...
