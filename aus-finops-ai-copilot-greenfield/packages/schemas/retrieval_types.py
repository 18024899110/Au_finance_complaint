"""Strict, shared contracts for domain-scoped retrieval.

Query text is permitted only in bounded in-memory request DTOs. Durable bundle DTOs
contain fingerprints and references, never raw or rewritten query text.
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.search_index_types import SearchCollectionFamily


class RetrievalDomain(StrEnum):
    CASE_ATTACHMENT = "case_attachment"
    TENANT_POLICY = "tenant_policy"
    OFFICIAL_POLICY = "official_policy"
    TENANT_EXPERIENCE = "tenant_experience"


class RetrievalPurpose(StrEnum):
    CASE_FACT_TARGETED_CHECK = "case_fact_targeted_check"
    CASE_QA = "case_qa"
    POLICY_ISSUE = "policy_issue"
    TENANT_EXPERIENCE = "tenant_experience"


class ScoreAvailability(StrEnum):
    VALUE = "value"
    NOT_EXPOSED = "not_exposed"
    NOT_COLLECTED = "not_collected"


class ScoreObservation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    availability: ScoreAvailability
    value: float | None = None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 ScoreObservation 所属的业务约束。
    # 3. 输出：返回签名约定的 'ScoreObservation'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def value_matches_availability(self) -> "ScoreObservation":
        if (self.availability is ScoreAvailability.VALUE) != (self.value is not None):
            raise ValueError("score value must exist only for availability=value")
        return self


class TrustedRetrievalScope(BaseModel):
    """Server-created scope injected by Tool Gateway, never model-controlled."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant_id: UUID
    case_id: UUID
    run_id: UUID
    turn_id: UUID
    actor_id: UUID
    agent_name: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    allowed_domains: frozenset[RetrievalDomain] = Field(min_length=1)
    authorization_policy_version: str = Field(min_length=1)
    official_authority_scope: "OfficialAuthorityScope | None" = None


class PolicyIssueQuery(BaseModel):
    """Transient policy query with deterministic two-attempt provenance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    issue_id: UUID
    query_text: str = Field(min_length=1)
    product_area: str = Field(min_length=1)
    jurisdiction: str = Field(min_length=1)
    applicability_date: date
    attempt_number: Literal[1, 2]
    parent_attempt_id: UUID | None = None
    rewrite_reason_code: str | None = None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 PolicyIssueQuery 所属的业务约束。
    # 3. 输出：返回签名约定的 'PolicyIssueQuery'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def attempt_provenance_is_complete(self) -> "PolicyIssueQuery":
        if self.attempt_number == 1:
            if self.parent_attempt_id is not None or self.rewrite_reason_code is not None:
                raise ValueError("attempt 1 cannot have rewrite provenance")
        elif self.parent_attempt_id is None or self.rewrite_reason_code is None:
            raise ValueError("attempt 2 requires parent_attempt_id and rewrite_reason_code")
        return self


class OfficialAuthorityScope(BaseModel):
    """An approved, server-resolved official source set for one policy domain."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    configuration_version_id: UUID
    configuration_version: int = Field(ge=1)
    product_area: str = Field(min_length=1)
    jurisdiction: str = Field(min_length=1)
    source_ids: tuple[UUID, ...] = Field(min_length=1)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 OfficialAuthorityScope 所属的业务约束。
    # 3. 输出：返回签名约定的 'OfficialAuthorityScope'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def source_ids_are_unique(self) -> "OfficialAuthorityScope":
        if len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("official authority scope source IDs must be unique")
        return self


class CaseAttachmentQuery(BaseModel):
    """Transient targeted Case-attachment query."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    query_text: str = Field(min_length=1)


type DomainRetrievalRequest = PolicyIssueQuery | CaseAttachmentQuery


class HybridCandidateRef(BaseModel):
    """Minimal Milvus candidate metadata, before PostgreSQL authority validation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_id: str = Field(min_length=1)
    chunk_id: UUID
    parent_chunk_id: UUID
    source_id: UUID
    source_version_id: UUID
    content_hash: str = Field(min_length=1)
    domain: RetrievalDomain
    fused_rank: int = Field(ge=1)
    fused_score: ScoreObservation
    dense_score: ScoreObservation
    bm25_score: ScoreObservation
    physical_collection: str = Field(min_length=1)
    embedding_config_version: str = Field(min_length=1)
    retrieval_config_version: str = Field(min_length=1)


class CandidateDropReason(StrEnum):
    WRONG_TENANT = "wrong_tenant"
    WRONG_CASE = "wrong_case"
    SOURCE_NOT_CURRENT = "source_not_current"
    SOURCE_NOT_ACTIVE = "source_not_active"
    NOT_APPROVED = "not_approved"
    DATE_NOT_APPLICABLE = "date_not_applicable"
    HASH_MISMATCH = "hash_mismatch"
    CONFIG_MISMATCH = "config_mismatch"
    NOT_SEARCHABLE = "not_searchable"
    NOT_FOUND = "not_found"


class ValidatedCandidateRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate: HybridCandidateRef
    canonical_chunk_id: UUID
    validation_version: int = Field(ge=1)


class RetrievalGapCode(StrEnum):
    NO_CANDIDATES = "no_candidates"
    INSUFFICIENT_COVERAGE = "insufficient_coverage"
    MISSING_APPLICABLE_POLICY = "missing_applicable_policy"
    OFFICIAL_INTERNAL_CONFLICT = "official_internal_conflict"
    REQUIRED_DOMAIN_UNAVAILABLE = "required_domain_unavailable"
    ATTEMPT_BUDGET_EXHAUSTED = "attempt_budget_exhausted"


class AliasActivationStatus(StrEnum):
    PENDING_SECOND_APPROVAL = "pending_second_approval"
    APPROVED = "approved"
    EXECUTED = "executed"
    REJECTED = "rejected"
    FAILED = "failed"


class SearchCollectionFamilyState(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    family: SearchCollectionFamily
    current_version_id: UUID | None
    current_physical_collection: str | None
    state_version: int = Field(ge=1)


class AliasActivation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    activation_id: UUID
    family: SearchCollectionFamily
    candidate_version_id: UUID
    expected_current_version_id: UUID | None
    first_approver_user_id: UUID
    second_approver_user_id: UUID | None
    hard_gate_snapshot_hash: str = Field(min_length=1)
    status: AliasActivationStatus
    version: int = Field(ge=1)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 AliasActivation 所属的业务约束。
    # 3. 输出：返回签名约定的 'AliasActivation'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def approvers_are_distinct(self) -> "AliasActivation":
        if self.second_approver_user_id == self.first_approver_user_id:
            raise ValueError("alias activation requires two different approvers")
        return self


class AliasActivationReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    activation_id: UUID
    family: SearchCollectionFamily
    previous_physical_collection: str | None
    current_physical_collection: str = Field(min_length=1)
    executed_at: datetime
    integrity_hash: str = Field(min_length=1)


class RetrievalExecutionConfigRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    embedding_config_version: str = Field(min_length=1)
    retrieval_config_version: str = Field(min_length=1)
    reranker_config_version: str = Field(min_length=1)
    schema_version: str = Field(min_length=1)
    physical_collections: dict[RetrievalDomain, str] = Field(min_length=1)


class RetrievalExecutionConfig(RetrievalExecutionConfigRef):
    """Evaluated configuration values, never implicit runtime defaults."""

    dense_metric_type: str = Field(min_length=1, max_length=32)
    dense_search_params: dict[str, int | float | str] = Field(min_length=1)
    dense_limit: int = Field(ge=1)
    bm25_limit: int = Field(ge=1)
    fused_limit: int = Field(ge=1)
    rrf_k: int = Field(ge=1)
    rerank_limit: int = Field(ge=1)
    reranker_cutoff: float
    request_timeout_ms: int = Field(ge=1)
    context_token_limit: int = Field(ge=1)


class QueryFingerprint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    digest: str = Field(min_length=1)
    key_version: str = Field(min_length=1)
    canonicalization_version: str = Field(min_length=1)


class FingerprintSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    input_fingerprint: QueryFingerprint
    request_signature: str = Field(min_length=1)


class TrustedFilterSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: RetrievalDomain
    tenant_id: UUID | None
    case_id: UUID | None
    product_area: str | None
    jurisdiction: str | None
    applicability_date: date | None
    official_scope_configuration_version_id: UUID | None = None
    official_source_ids: tuple[UUID, ...] = ()


class TrustedMilvusFilter(BaseModel):
    """Server-built filter metadata, not a client or Agent-provided expression."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: RetrievalDomain
    expression: str = Field(min_length=1)
    summary: TrustedFilterSummary


class CandidateValidationRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_id: str = Field(min_length=1)
    accepted: bool
    drop_reason: CandidateDropReason | None
    authoritative_source_version_id: UUID | None
    authoritative_content_hash: str | None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 CandidateValidationRecord 所属的业务约束。
    # 3. 输出：返回签名约定的 'CandidateValidationRecord'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def acceptance_matches_drop_reason(self) -> "CandidateValidationRecord":
        if self.accepted == (self.drop_reason is not None):
            raise ValueError("accepted candidates have no drop reason; rejected candidates require one")
        return self


class CandidateValidationBatch(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    accepted: tuple[ValidatedCandidateRef, ...]
    records: tuple[CandidateValidationRecord, ...]
    drop_counts: dict[CandidateDropReason, int]


class ContextTokenBudget(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    maximum_tokens: int = Field(ge=1)
    tokenizer_version: str = Field(min_length=1)
