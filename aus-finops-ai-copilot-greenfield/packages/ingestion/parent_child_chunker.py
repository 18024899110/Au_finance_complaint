"""Deterministic, structure-aware Parent/Child chunk construction."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID, uuid5

from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.page_models import CanonicalPage
from packages.schemas.attachment_types import ExtractionQuality

_NAMESPACE = UUID("63f7eafc-00ec-4f9c-9c4c-fb31daac6f61")


class Tokenizer(Protocol):
    identity: str

    # 1. 输入：调用方传入的 self、text。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 Tokenizer 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def count(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class ParentChunk:
    chunk_id: UUID
    ordinal: int
    canonical_text: str
    search_text: str
    token_count: int
    first_page_number: int
    last_page_number: int
    locator: dict[str, object]
    extraction_quality: ExtractionQuality


@dataclass(frozen=True, slots=True)
class ChildChunk:
    chunk_id: UUID
    parent_chunk_id: UUID
    ordinal: int
    canonical_text: str
    search_text: str
    token_count: int
    first_page_number: int
    last_page_number: int
    locator: dict[str, object]
    extraction_quality: ExtractionQuality


@dataclass(frozen=True, slots=True)
class ChunkSet:
    parents: tuple[ParentChunk, ...]
    children: tuple[ChildChunk, ...]


class ParentChildChunker:
    # 1. 输入：调用方传入的 self、tokenizer。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ParentChildChunker 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, *, tokenizer: Tokenizer) -> None:
        self._tokenizer = tokenizer

    # 1. 输入：调用方传入的 self、tenant_id、source_version_id、pages、config。
    # 2. 逻辑：按配置切分受控文档内容，并遵守 ParentChildChunker 所属的业务约束。
    # 3. 输出：返回签名约定的 ChunkSet；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def chunk(
        self,
        *,
        tenant_id: UUID,
        source_version_id: UUID,
        pages: tuple[CanonicalPage, ...],
        config: ChunkingConfig,
    ) -> ChunkSet:
        if self._tokenizer.identity != config.tokenizer_identity:
            raise ValueError("tokenizer does not match the versioned chunking config")
        parents: list[ParentChunk] = []
        children: list[ChildChunk] = []
        for page in pages:
            for section_ordinal, text in enumerate(_sections(page.canonical_text), start=1):
                for segment_ordinal, parent_text in enumerate(
                    _split(text, config.parent_max_tokens), start=1
                ):
                    parent_ordinal = len(parents) + 1
                    path = f"page:{page.page_number}:section:{section_ordinal}:parent:{segment_ordinal}"
                    parent_id = _chunk_id(
                        tenant_id=tenant_id,
                        source_version_id=source_version_id,
                        structure_path=path,
                        text=parent_text,
                        config_version=config.version,
                    )
                    parent = ParentChunk(
                        chunk_id=parent_id,
                        ordinal=parent_ordinal,
                        canonical_text=parent_text,
                        search_text=parent_text,
                        token_count=self._tokenizer.count(parent_text),
                        first_page_number=page.page_number,
                        last_page_number=page.page_number,
                        locator={"page_number": page.page_number, "structure_path": path},
                        extraction_quality=page.quality.quality,
                    )
                    parents.append(parent)
                    for child_text in _overlapping_split(
                        parent_text,
                        config.child_max_tokens,
                        config.child_overlap_tokens,
                    ):
                        child_ordinal = len(children) + 1
                        child_path = f"{path}:child:{child_ordinal}"
                        children.append(
                            ChildChunk(
                                chunk_id=_chunk_id(
                                    tenant_id=tenant_id,
                                    source_version_id=source_version_id,
                                    structure_path=child_path,
                                    text=child_text,
                                    config_version=config.version,
                                ),
                                parent_chunk_id=parent_id,
                                ordinal=child_ordinal,
                                canonical_text=child_text,
                                search_text=child_text,
                                token_count=self._tokenizer.count(child_text),
                                first_page_number=page.page_number,
                                last_page_number=page.page_number,
                                locator={"page_number": page.page_number, "structure_path": child_path},
                                extraction_quality=page.quality.quality,
                            )
                        )
        return ChunkSet(parents=tuple(parents), children=tuple(children))

    # 1. 输入：调用方传入的 self、source_id、source_version_id、pages、config。
    # 2. 逻辑：按配置切分受控文档内容，并遵守 ParentChildChunker 所属的业务约束。
    # 3. 输出：返回签名约定的 ChunkSet；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def chunk_platform(
        self,
        *,
        source_id: UUID,
        source_version_id: UUID,
        pages: tuple[CanonicalPage, ...],
        config: ChunkingConfig,
    ) -> ChunkSet:
        """Build platform-global IDs from an official source, never a tenant surrogate.

        The older ``chunk`` API names its deterministic namespace argument ``tenant_id``.
        Official content has no tenant.  Its source UUID is therefore used only as an input to the
        stable UUID calculation and is never persisted into a tenant column.
        """
        return self.chunk(
            tenant_id=source_id,
            source_version_id=source_version_id,
            pages=pages,
            config=config,
        )


# 1. 输入：调用方传入的 text。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _sections(text: str) -> tuple[str, ...]:
    return tuple(section.strip() for section in text.split("\n") if section.strip())


# 1. 输入：调用方传入的 text、max_tokens。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _split(text: str, max_tokens: int) -> tuple[str, ...]:
    words = text.split()
    return tuple(" ".join(words[index : index + max_tokens]) for index in range(0, len(words), max_tokens))


# 1. 输入：调用方传入的 text、max_tokens、overlap_tokens。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _overlapping_split(text: str, max_tokens: int, overlap_tokens: int) -> tuple[str, ...]:
    words = text.split()
    step = max_tokens - overlap_tokens
    return tuple(" ".join(words[index : index + max_tokens]) for index in range(0, len(words), step))


# 1. 输入：调用方传入的 tenant_id、source_version_id、structure_path、text、config_version。
# 2. 逻辑：按配置切分受控文档内容，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _chunk_id(
    *,
    tenant_id: UUID,
    source_version_id: UUID,
    structure_path: str,
    text: str,
    config_version: str,
) -> UUID:
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return uuid5(
        _NAMESPACE,
        ":".join((str(tenant_id), str(source_version_id), structure_path, content_hash, config_version)),
    )
