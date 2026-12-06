"""Reference-only retrieval Bundle contracts.

These models deliberately contain IDs, fingerprints, and integrity values only. Query text and
retrieved document text stay in bounded in-memory execution objects.
"""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.retrieval_types import RetrievalDomain, RetrievalPurpose


class QueryAttemptKind(StrEnum):
    ORIGINAL = "original"
    CONTROLLED_REWRITE = "controlled_rewrite"


class RetrievalAttemptRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    attempt_id: UUID
    kind: QueryAttemptKind
    attempt_number: Literal[1, 2]
    parent_attempt_id: UUID | None
    query_fingerprint: str
    fingerprint_key_version: str
    canonicalization_version: str
    rewrite_reason_code: str | None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 RetrievalAttemptRef 所属的业务约束。
    # 3. 输出：返回签名约定的 'RetrievalAttemptRef'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def attempt_provenance_is_complete(self) -> "RetrievalAttemptRef":
        if self.attempt_number == 1:
            if self.kind is not QueryAttemptKind.ORIGINAL:
                raise ValueError("attempt 1 must be original")
            if self.parent_attempt_id is not None or self.rewrite_reason_code is not None:
                raise ValueError("attempt 1 cannot have rewrite provenance")
        else:
            if self.kind is not QueryAttemptKind.CONTROLLED_REWRITE:
                raise ValueError("attempt 2 must be a controlled rewrite")
            if self.parent_attempt_id is None or self.rewrite_reason_code is None:
                raise ValueError("attempt 2 requires parent and reason")
        return self


class RetrievalBundleRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    bundle_id: UUID
    tenant_id: UUID
    case_id: UUID
    run_id: UUID
    turn_id: UUID
    purpose: RetrievalPurpose
    input_fingerprint: str = Field(min_length=1)
    request_signature: str = Field(min_length=1)
    attempts: tuple[RetrievalAttemptRef, ...] = Field(min_length=1, max_length=2)
    selected_chunk_ids: tuple[UUID, ...]
    embedding_config_version: str = Field(min_length=1)
    retrieval_config_version: str = Field(min_length=1)
    integrity_hash: str = Field(min_length=1)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 RetrievalBundleRef 所属的业务约束。
    # 3. 输出：返回签名约定的 'RetrievalBundleRef'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def attempts_are_ordered_and_parented(self) -> "RetrievalBundleRef":
        first_attempt = self.attempts[0]
        if first_attempt.attempt_number != 1:
            raise ValueError("the first bundle attempt must be attempt 1")
        if len(self.attempts) == 2:
            second_attempt = self.attempts[1]
            if (
                second_attempt.attempt_number != 2
                or second_attempt.parent_attempt_id != first_attempt.attempt_id
            ):
                raise ValueError("attempt 2 must be parented by bundle attempt 1")
        return self


class BundleHydrationSelection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    selection_id: UUID
    child_chunk_id: UUID
    parent_chunk_id: UUID
    neighbor_chunk_ids: tuple[UUID, ...]
    source_id: UUID
    source_version_id: UUID
    content_hash: str
    domain: RetrievalDomain
    citation_ref: str
    selection_order: int = Field(ge=1)


class BundleHydrationProjection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    bundle: RetrievalBundleRef
    selections: tuple[BundleHydrationSelection, ...]
    finalized: bool


class ContextSection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: UUID
    source_version_id: UUID
    child_chunk_id: UUID
    parent_chunk_id: UUID
    domain: RetrievalDomain
    untrusted_canonical_text: str
    locator: dict[str, object]
    citation_ref: str
    token_count: int = Field(ge=0)


class HydratedRetrievalContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    bundle_id: UUID
    sections: tuple[ContextSection, ...]
    total_tokens: int = Field(ge=0)
    omitted_chunk_ids: tuple[UUID, ...]
    hydration_integrity_hash: str
