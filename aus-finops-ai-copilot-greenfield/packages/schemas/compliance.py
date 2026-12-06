"""Strict Compliance and human-review contracts shared across Plan 06 boundaries."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.runtime_state import DomainObjectRef


class _ComplianceContract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ComplianceStatus(StrEnum):
    RUNNING = "running"
    REQUIRES_HUMAN_REVIEW = "requires_human_review"
    PASSED = "passed"
    BLOCKED = "blocked"


class FindingSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class FindingDisposition(StrEnum):
    ACCEPTED_REVIEWABLE_RISK = "accepted_reviewable_risk"
    REMEDIATED_BY_NEW_DRAFT = "remediated_by_new_draft"
    REJECTED = "rejected"


class DraftReviewTaskType(StrEnum):
    FACT_CONFLICT = "fact_conflict"
    POLICY_GAP = "policy_gap"
    REVIEWABLE_FINDING = "reviewable_finding"
    FINAL_APPROVAL = "final_approval"


class DraftReviewTaskStatus(StrEnum):
    OPEN = "open"
    ASSIGNED = "assigned"
    IN_REVIEW = "in_review"
    RESOLVED = "resolved"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


class DraftReviewResolution(StrEnum):
    PROVIDE_DOMAIN_INPUT = "provide_domain_input"
    REQUEST_REVISION = "request_revision"
    ACCEPT_REVIEWABLE_RISK = "accept_reviewable_risk"
    REJECT_DRAFT = "reject_draft"


class ComplianceEvaluationRef(_ComplianceContract):
    evaluation_id: UUID
    draft_version_id: UUID
    evaluation_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: ComplianceStatus
    state_version: int = Field(ge=1)


class DeterministicFindingResult(_ComplianceContract):
    """Reference-safe deterministic finding details required by Compliance persistence."""

    finding_ref: DomainObjectRef
    finding_type: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    severity: FindingSeverity
    blocking: bool
    reviewable: bool
    hard_block: bool


class DeterministicComplianceResult(_ComplianceContract):
    draft_version_id: UUID
    ruleset_version: str = Field(min_length=1)
    result_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    finding_refs: tuple[DomainObjectRef, ...]
    findings: tuple[DeterministicFindingResult, ...]
    hard_blocked: bool


class EffectiveComplianceResult(_ComplianceContract):
    evaluation: ComplianceEvaluationRef
    effective_blocking_finding_ids: tuple[UUID, ...]
    warning_finding_ids: tuple[UUID, ...]
    accepted_reviewable_finding_ids: tuple[UUID, ...]


class DraftReviewResolutionRequest(_ComplianceContract):
    resolution: DraftReviewResolution
    reason: str = Field(min_length=1)
    support_artifact_id: UUID | None = None
    expected_task_version: int = Field(ge=1)
