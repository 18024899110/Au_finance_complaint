"""Immutable contracts for reproducible evaluation evidence."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DatasetSplitRole(StrEnum):
    TUNING = "tuning"
    LOCKED_HOLDOUT = "locked_holdout"
    HARD_SECURITY = "hard_security"
    CAPACITY = "capacity"
    BUSINESS_UAT = "business_uat"


class EvaluationArtifactRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    artifact_id: str = Field(min_length=1, max_length=200)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ExperimentDatasetManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset_id: str = Field(min_length=1, max_length=200)
    dataset_version: str = Field(min_length=1, max_length=100)
    manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_grouping_level: Literal["case", "attachment", "source_version", "source_document"]
    split_group_hashes: dict[DatasetSplitRole, tuple[str, ...]]
    governance_refs: tuple[EvaluationArtifactRef, ...] = Field(min_length=1)


class TrialPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    deterministic: bool
    pilot_variance_ref: EvaluationArtifactRef | None
    repetitions: int = Field(ge=1)
    seeds: tuple[int, ...] = Field(min_length=1)
    sampling_parameters: dict[str, int | float | str | bool]
    summary_statistics: tuple[str, ...] = Field(min_length=1)
    confidence_interval_method: str | None


class LatencyMeasurementPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    warmup_runs: int = Field(ge=0)
    measured_runs: int = Field(ge=1)
    measure_cold_path: bool
    measure_warm_path: bool
    workload_shape_ref: EvaluationArtifactRef
    resource_ceiling_ref: EvaluationArtifactRef
    stop_conditions: tuple[str, ...] = Field(min_length=1)
    invalid_run_reason_codes: tuple[str, ...] = Field(min_length=1)


class HumanLabelingPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    rubric_ref: EvaluationArtifactRef
    required_labeler_roles: tuple[str, ...] = Field(min_length=1)
    independent_judgment_required: bool
    adjudication_policy_ref: EvaluationArtifactRef
    agreement_metric: str = Field(min_length=1)


class CandidateSelectionPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    stopping_rule: str = Field(min_length=1)
    eligibility_gate_ids: tuple[str, ...] = Field(min_length=1)
    tie_break_order: tuple[str, ...] = Field(min_length=1)
    pareto_dimensions: tuple[str, ...] = Field(min_length=1)
    rejection_reason_codes: tuple[str, ...] = Field(min_length=1)


class ExperimentProtocol(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    protocol_version: str = Field(min_length=1, max_length=100)
    protocol_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    parameter_keys: tuple[str, ...] = Field(min_length=1)
    approved_candidate_space_ref: EvaluationArtifactRef
    split_manifest_ref: EvaluationArtifactRef
    grouping_keys: tuple[str, ...] = Field(min_length=1)
    primary_metrics: tuple[str, ...] = Field(min_length=1)
    secondary_metrics: tuple[str, ...] = Field(min_length=1)
    required_slices: tuple[str, ...] = Field(min_length=1)
    hard_gate_ids: tuple[str, ...] = Field(min_length=1)
    trial_policy: TrialPolicy
    latency_policy: LatencyMeasurementPolicy
    labeling_policy: HumanLabelingPolicy
    selection_policy: CandidateSelectionPolicy


class TrialSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_id: str = Field(min_length=1)
    slice_id: str = Field(min_length=1)
    sample_count: int = Field(ge=0)
    estimate: float
    variance: float | None = None
    interval_lower: float | None = None
    interval_upper: float | None = None
    error_count: int = Field(ge=0)
    missing_row_count: int = Field(ge=0)


class ProtocolViolation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    reason_code: str = Field(min_length=1)
    artifact_id: str | None = None


class CandidateDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate_id: str = Field(min_length=1)
    outcome: Literal["eligible", "rejected"]
    met_eligibility_gate_ids: tuple[str, ...]
    rejection_reason_codes: tuple[str, ...]


class CandidateProvenance(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate_id: str = Field(min_length=1)
    contributor_ids: tuple[str, ...] = Field(min_length=1)


class HumanLabelRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label_id: str = Field(min_length=1)
    candidate_id: str = Field(min_length=1)
    labeler_id: str = Field(min_length=1)
    labeler_roles: tuple[str, ...] = Field(min_length=1)
    judgment: str = Field(min_length=1)


class AdjudicationRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    adjudication_id: str = Field(min_length=1)
    candidate_id: str = Field(min_length=1)
    disputed_label_ids: tuple[str, ...] = Field(min_length=2)
    adjudicator_ids: tuple[str, ...] = Field(min_length=1)
    outcome: str = Field(min_length=1)


class EvaluationReportEnvelope(BaseModel):
    """Evidence only. Approval and activation remain outside this subsystem."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str = Field(min_length=1)
    protocol_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    dataset_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    code_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    dependency_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    environment_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    corpus_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    configuration_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    hard_gate_results: dict[str, bool]
    metric_summaries: tuple[TrialSummary, ...] = Field(min_length=1)
    candidate_decisions: tuple[CandidateDecision, ...] = Field(min_length=1)
    disposition: Literal["evidence_ready", "rejected"]
    report_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
