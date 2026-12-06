"""Content-addressed contracts for retrieval experiments, never runtime activation."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.goldset.documents.contracts import EvaluationArtifactRef, TrialSummary
from packages.goldset.protocol import DatasetPartition
from packages.schemas.retrieval_types import RetrievalDomain


class RetrievalGoldExample(BaseModel):
    """Synthetic or rights-cleared retrieval truth, including the evaluation query."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    example_id: str = Field(min_length=1)
    source_group_id: str = Field(min_length=1)
    split_role: DatasetPartition
    domain: RetrievalDomain
    synthetic_or_approved_query: str = Field(min_length=1)
    expected_chunk_ids: frozenset[UUID] = Field(default_factory=frozenset)
    acceptable_alternative_chunk_ids: frozenset[UUID] = Field(default_factory=frozenset)
    expected_source_version_ids: frozenset[UUID] = Field(default_factory=frozenset)
    required_coverage_labels: frozenset[str] = Field(min_length=1)
    expected_no_answer: bool
    hard_security_scenario: str | None = None
    governance_ref: str = Field(min_length=1)
    content_classification: Literal["synthetic", "rights_cleared"]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 RetrievalGoldExample 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalGoldExample；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    @model_validator(mode="after")
    def expected_references_match_no_answer(self) -> RetrievalGoldExample:
        references = (
            self.expected_chunk_ids
            | self.acceptable_alternative_chunk_ids
            | self.expected_source_version_ids
        )
        if self.expected_no_answer and references:
            raise ValueError("no-answer examples cannot declare expected retrieval references")
        if not self.expected_no_answer and (
            not self.expected_chunk_ids or not self.expected_source_version_ids
        ):
            raise ValueError("answer examples require expected chunks and source versions")
        if self.expected_chunk_ids & self.acceptable_alternative_chunk_ids:
            raise ValueError("expected and acceptable alternative chunk IDs must not overlap")
        return self


class RetrievalGoldSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset_id: str = Field(min_length=1)
    dataset_version: str = Field(min_length=1)
    manifest_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    corpus_manifest_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    examples: tuple[RetrievalGoldExample, ...] = Field(min_length=1)


class EvaluatedRetrievalConfiguration(BaseModel):
    """A fully described candidate, still requiring evaluation and human approval."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate_id: str = Field(min_length=1)
    embedding_provider: str = Field(min_length=1)
    embedding_model_id: str = Field(min_length=1)
    embedding_dimension: int = Field(ge=1)
    reranker_provider: str = Field(min_length=1)
    reranker_model_id: str = Field(min_length=1)
    child_chunk_size: int = Field(ge=1)
    parent_chunk_size: int = Field(ge=1)
    overlap: int = Field(ge=0)
    dense_limit: int = Field(ge=1)
    bm25_limit: int = Field(ge=1)
    fused_limit: int = Field(ge=1)
    rrf_k: int = Field(ge=1)
    rerank_limit: int = Field(ge=1)
    hnsw_parameters: dict[str, int | float | str] = Field(min_length=1)
    bm25_parameters: dict[str, int | float | str] = Field(min_length=1)
    reranker_cutoff: float
    neighbor_limit_per_side: int = Field(ge=0)
    context_token_limit: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    timeout_ms: int = Field(ge=1)
    experiment_protocol_ref: EvaluationArtifactRef
    configuration_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class RetrievalEvaluationReport(BaseModel):
    """Signed evaluation evidence which cannot itself enable a retrieval configuration."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: Literal["pgvector_baseline", "milvus_candidate"]
    dataset_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    corpus_manifest_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    configuration_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    experiment_protocol_hash: str = Field(min_length=1)
    metrics: dict[str, float | int | bool]
    metric_slices: dict[str, dict[str, float | int | bool]]
    trial_summaries: tuple[TrialSummary, ...]
    resource_observations: dict[str, float | int]
    hard_security_passed: bool
    errors: tuple[str, ...]
    report_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    signature_ref: str = Field(min_length=1)
    activation_eligible: Literal[False] = False
