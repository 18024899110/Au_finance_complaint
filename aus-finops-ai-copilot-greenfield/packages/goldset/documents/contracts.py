"""Contracts for the governed Document/OCR experiment.

These objects only record experiment evidence. They cannot approve a threshold, change
attachment readiness, or select a runtime configuration.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from packages.goldset.protocol import DatasetPartition
from packages.schemas.attachment_types import ExtractionQuality


class EvaluationArtifactRef(BaseModel):
    """Content-addressed reference to governed evaluation evidence."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    artifact_id: str = Field(min_length=1)
    content_hash: str = Field(min_length=1)
    location: str = Field(min_length=1)


class TrialStatus(StrEnum):
    COMPLETED = "completed"
    ERROR = "error"
    MISSING = "missing"


class TrialSummary(BaseModel):
    """Content-free summary of one page-level adapter result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    trial_id: str = Field(min_length=1)
    partition: DatasetPartition
    source_group: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    status: TrialStatus
    metrics: dict[str, float | int | bool] = Field(default_factory=dict)
    elapsed_milliseconds: float | None = Field(default=None, ge=0)
    resource_use: dict[str, float | int] = Field(default_factory=dict)
    error_code: str | None = None


class MaterialFieldTruth(BaseModel):
    """Synthetic or rights-cleared expected field identified by a page locator."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    field_id: str = Field(min_length=1)
    value: str
    locator: str = Field(min_length=1)
    materiality: str = Field(pattern="^(low|medium|high)$")


class PageLocatorTruth(BaseModel):
    """Exact canonical page locators. No per-word/block confidence is permitted."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reading_order: tuple[str, ...] = Field(default_factory=tuple)
    table_locators: tuple[str, ...] = Field(default_factory=tuple)
    cell_locators: tuple[str, ...] = Field(default_factory=tuple)


class DocumentOcrPageTruth(BaseModel):
    """A page record for a synthetic or governance-approved Gold Set document."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str = Field(min_length=1)
    source_group: str = Field(min_length=1)
    partition: DatasetPartition
    page_number: int = Field(ge=1)
    source_file_hash: str = Field(min_length=1)
    governance_ref: str = Field(min_length=1)
    content_classification: str = Field(pattern="^(synthetic|rights_cleared)$")
    coverage_tags: tuple[str, ...] = Field(min_length=1)
    canonical_text: str
    locators: PageLocatorTruth
    material_fields: tuple[MaterialFieldTruth, ...] = Field(default_factory=tuple)
    expected_quality: ExtractionQuality
    expected_suspicious_content: bool
    score_diagnostic_target: float | None = Field(default=None, ge=0, le=1)


class DocumentOcrEvaluationConfiguration(BaseModel):
    """A bounded candidate definition that is still non-activating by itself."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate_id: str = Field(min_length=1)
    sanitizer_config_version: str = Field(min_length=1)
    ocr_engine_id: str = Field(min_length=1)
    ocr_engine_version: str = Field(min_length=1)
    ocr_preprocessing_config_version: str = Field(min_length=1)
    extraction_quality_policy_version: str = Field(min_length=1)
    suspicious_content_policy_version: str = Field(min_length=1)
    page_quality_score_candidates: tuple[float, ...]
    suspicious_score_threshold_candidates: tuple[float, ...]
    experiment_protocol_ref: EvaluationArtifactRef
    environment_hash: str = Field(min_length=1)
    configuration_hash: str = Field(min_length=1)
    candidate_approval_ref: str | None = None


class DocumentOcrEvaluationReport(BaseModel):
    """Signed evidence envelope; it is never a runtime activation decision."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset_hash: str = Field(min_length=1)
    configuration_hash: str = Field(min_length=1)
    experiment_protocol_hash: str = Field(min_length=1)
    metrics: dict[str, float | int | bool]
    metric_slices: dict[str, dict[str, float | int | bool]]
    trial_summaries: tuple[TrialSummary, ...]
    hard_security_passed: bool
    errors: tuple[str, ...]
    report_hash: str = Field(min_length=1)
    signature_ref: str = Field(min_length=1)
    activation_eligible: bool = False

