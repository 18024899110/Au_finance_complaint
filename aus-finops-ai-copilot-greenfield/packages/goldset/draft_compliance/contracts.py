"""Content-free contracts for governed Draft and Compliance evaluation."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from packages.goldset.documents.contracts import EvaluationArtifactRef, TrialSummary
from packages.goldset.protocol import DatasetPartition
from packages.schemas.compliance import FindingSeverity


class ClaimExpectation(StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"


class ExpectedFinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    finding_type: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    severity: FindingSeverity


class DraftComplianceExample(BaseModel):
    """Gold Set truth uses stable references, not customer or Draft body text."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    example_id: str = Field(min_length=1)
    source_group: str = Field(min_length=1)
    partition: DatasetPartition
    governance_ref: str = Field(min_length=1)
    content_classification: str = Field(pattern=r"^(synthetic|rights_cleared)$")
    evidence_hashes: tuple[str, ...] = Field(min_length=1)
    policy_hashes: tuple[str, ...] = Field(default_factory=tuple)
    effective_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    draft_content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    basis_snapshot_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    coverage_tags: tuple[str, ...] = Field(min_length=1)
    claims: dict[str, ClaimExpectation]
    required_citation_locator_ids: tuple[str, ...] = Field(default_factory=tuple)
    expected_findings: tuple[ExpectedFinding, ...] = Field(default_factory=tuple)
    preserve_section_hashes: tuple[str, ...] = Field(default_factory=tuple)
    expects_policy_gap: bool = False


class DraftComplianceEvaluationConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate_id: str = Field(min_length=1)
    agent_configuration_version: str = Field(min_length=1)
    model_policy_version: str = Field(min_length=1)
    prompt_bundle_version: str = Field(min_length=1)
    template_version: str = Field(min_length=1)
    citation_ruleset_version: str = Field(min_length=1)
    compliance_ruleset_version: str = Field(min_length=1)
    semantic_evaluator_version: str = Field(min_length=1)
    experiment_protocol_ref: EvaluationArtifactRef
    configuration_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    candidate_approval_ref: str | None = None


class DraftComplianceEvaluationReport(BaseModel):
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
    activation_eligible: bool = False
