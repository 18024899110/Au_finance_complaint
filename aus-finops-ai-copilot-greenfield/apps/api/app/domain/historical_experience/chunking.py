"""Build immutable, sanitized Parent/Child experience chunks from a governed profile."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from uuid import UUID, uuid5

_EXPERIENCE_CHUNK_NAMESPACE = UUID("d0da8dde-faa1-4941-8da5-1ec9b8b83d2b")


class ExperienceChunkingError(ValueError):
    """The approved canonical experience projection cannot be safely chunked."""


@dataclass(frozen=True, slots=True)
class ExperienceChunkProfile:
    config_version: str
    max_characters: int

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceChunkProfile 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __post_init__(self) -> None:
        if not self.config_version.strip():
            raise ExperienceChunkingError("chunk_profile_config_version_required")
        if self.max_characters <= 0:
            raise ExperienceChunkingError("max_characters_must_be_positive")


@dataclass(frozen=True, slots=True)
class ExperienceChunkDraft:
    chunk_id: UUID
    parent_chunk_id: UUID | None
    chunk_kind: str
    ordinal: int
    sanitized_text: str
    content_hash: str
    chunk_config_version: str


@dataclass(frozen=True, slots=True)
class ExperienceChunkSet:
    parent: ExperienceChunkDraft
    children: tuple[ExperienceChunkDraft, ...]


# 1. 输入：调用方传入的 version_id、canonical_search_text、profile。
# 2. 逻辑：组装领域对象或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceChunkSet；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def build_experience_chunks(
    *,
    version_id: UUID,
    canonical_search_text: str,
    profile: ExperienceChunkProfile,
) -> ExperienceChunkSet:
    canonical = " ".join(canonical_search_text.split())
    if not canonical:
        raise ExperienceChunkingError("canonical_search_text_required")
    parent_id = _chunk_id(version_id=version_id, kind="parent", ordinal=0, text=canonical)
    parent = ExperienceChunkDraft(
        chunk_id=parent_id,
        parent_chunk_id=None,
        chunk_kind="parent",
        ordinal=0,
        sanitized_text=canonical,
        content_hash=_content_hash(canonical),
        chunk_config_version=profile.config_version,
    )
    children = tuple(
        ExperienceChunkDraft(
            chunk_id=_chunk_id(version_id=version_id, kind="child", ordinal=ordinal, text=text),
            parent_chunk_id=parent_id,
            chunk_kind="child",
            ordinal=ordinal,
            sanitized_text=text,
            content_hash=_content_hash(text),
            chunk_config_version=profile.config_version,
        )
        for ordinal, text in enumerate(_split(canonical, profile.max_characters), start=1)
    )
    return ExperienceChunkSet(parent=parent, children=children)


# 1. 输入：调用方传入的 text、max_characters。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _split(text: str, max_characters: int) -> tuple[str, ...]:
    words = text.split(" ")
    chunks: list[str] = []
    current: list[str] = []
    current_size = 0
    for word in words:
        proposed_size = current_size + len(word) + (1 if current else 0)
        if current and proposed_size > max_characters:
            chunks.append(" ".join(current))
            current, current_size = [], 0
        if len(word) > max_characters:
            if current:
                chunks.append(" ".join(current))
                current, current_size = [], 0
            chunks.extend(word[index : index + max_characters] for index in range(0, len(word), max_characters))
            continue
        current.append(word)
        current_size += len(word) + (1 if current_size else 0)
    if current:
        chunks.append(" ".join(current))
    return tuple(chunks)


# 1. 输入：调用方传入的 version_id、kind、ordinal、text。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _chunk_id(*, version_id: UUID, kind: str, ordinal: int, text: str) -> UUID:
    return uuid5(_EXPERIENCE_CHUNK_NAMESPACE, f"{version_id}:{kind}:{ordinal}:{_content_hash(text)}")


# 1. 输入：调用方传入的 text。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
