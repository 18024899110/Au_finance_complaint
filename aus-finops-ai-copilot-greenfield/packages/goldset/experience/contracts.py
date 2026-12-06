"""Content-addressed contracts for privacy and experience retrieval evaluation.

These contracts deliberately contain category codes and fingerprints only.  They are not a
transport for source Cases, customer text, pseudonym maps, or model prompts.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.goldset.documents.contracts import EvaluationArtifactRef, TrialSummary
from packages.goldset.protocol import DatasetPartition


class ExperienceEvaluationExample(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    example_id: str = Field(min_length=1)
    source_group_id: str = Field(min_length=1)
    split_role: DatasetPartition
    category_codes: frozenset[str] = Field(min_length=1)
    direct_identifier_categories: frozenset[str] = Field(default_factory=frozenset)
    expected_hard_block: bool
    expected_reidentification_block: bool
    expected_retrieval_version_ids: frozenset[str] = Field(default_factory=frozenset)
    expected_no_answer: bool
    required_difference_labels: frozenset[str] = Field(default_factory=frozenset)
    governance_ref: str = Field(min_length=1)
    content_classification: Literal["synthetic", "rights_cleared"]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：验证输入、报告或交付门禁，并遵守 ExperienceEvaluationExample 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceEvaluationExample；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    @model_validator(mode="after")
    def validate_retrieval_labels(self) -> ExperienceEvaluationExample:
        if self.expected_no_answer and self.expected_retrieval_version_ids:
            raise ValueError("no-answer examples cannot declare expected versions")
        if not self.expected_no_answer and not self.expected_retrieval_version_ids:
            raise ValueError("answer examples require expected versions")
        if self.content_classification == "synthetic" and "synthetic" not in self.governance_ref:
            raise ValueError("synthetic examples require a synthetic governance reference")
        return self


class ExperienceEvaluationConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate_id: str = Field(min_length=1)
    detector_bundle_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    generalization_policy_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    reidentification_policy_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    retrieval_config_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    experiment_protocol_ref: EvaluationArtifactRef
    candidate_approval_ref: str | None = None
    configuration_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class ExperienceEvaluationReport(BaseModel):
    """Signed evidence which can never create a tenant enablement configuration."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    configuration_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    experiment_protocol_hash: str = Field(min_length=1)
    metrics: dict[str, float | int | bool]
    metric_slices: dict[str, dict[str, float | int | bool]]
    trial_summaries: tuple[TrialSummary, ...]
    hard_security_passed: bool
    errors: tuple[str, ...]
    report_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    signature_ref: str = Field(min_length=1)
    activation_eligible: Literal[False] = False
