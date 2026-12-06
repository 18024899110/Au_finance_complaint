"""Strict contracts for tenant-isolated, deidentified case experience.

These DTOs intentionally contain projections and references only.  They are not a transport
for raw Cases, customer identifiers, pseudonym maps, vectors, or model reasoning.
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ExperienceLifecycleStatus(StrEnum):
    CANDIDATE_GENERATION_PENDING = "candidate_generation_pending"
    SANITIZING = "sanitizing"
    PRIVACY_REVIEW_PENDING = "privacy_review_pending"
    KNOWLEDGE_REVIEW_PENDING = "knowledge_review_pending"
    INDEXING_PENDING = "indexing_pending"
    PUBLISHED = "published"
    GENERATION_FAILED = "generation_failed"
    PRIVACY_REJECTED = "privacy_rejected"
    KNOWLEDGE_REJECTED = "knowledge_rejected"
    INDEXING_FAILED = "indexing_failed"
    HIGH_RISK_EXCLUDED = "high_risk_excluded"
    CAPACITY_DEFERRED = "capacity_deferred"
    SUSPENDED = "suspended"
    WITHDRAWN = "withdrawn"
    SUPERSEDED = "superseded"
    EXPIRED = "expired"


class ExperienceApprovalStage(StrEnum):
    PRIVACY = "privacy"
    KNOWLEDGE = "knowledge"


class PrivacyRiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ExperienceAgentPurpose(StrEnum):
    CASE_QA = "case_qa"
    DRAFT = "draft"


class ExperienceUseMode(StrEnum):
    AUTO = "auto"
    DISABLED = "disabled"


class ExperienceVersionRef(_Frozen):
    experience_id: UUID
    version_id: UUID
    version_no: int = Field(ge=1)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    lifecycle_status: ExperienceLifecycleStatus


class ExperienceSourceSnapshotRef(_Frozen):
    snapshot_id: UUID
    snapshot_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_case_version: int = Field(ge=1)
    approved_draft_version_id: UUID
    draft_content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    compliance_evaluation_id: UUID
    approval_decision_id: UUID


class PrivacyAssessmentRef(_Frozen):
    assessment_id: UUID
    version_id: UUID
    detector_bundle_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    generalization_policy_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    residual_scan_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    fidelity_result_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    risk_level: PrivacyRiskLevel
    publishable: bool


class CaseEligibilitySnapshot(_Frozen):
    tenant_id: UUID
    case_id: UUID
    case_version: int = Field(ge=1)
    case_status: str
    final_outcome_code: str | None
    approved_draft_version_id: UUID | None
    approved_draft_content_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    compliance_evaluation_id: UUID | None
    compliance_passed: bool
    approval_current: bool
    has_reopen_or_appeal: bool
    has_reinvestigation: bool
    has_legal_hold: bool
    is_quarantined: bool
    is_excluded: bool


class TenantExperienceFeatureConfigRef(_Frozen):
    tenant_id: UUID
    config_version_id: UUID
    enabled: bool
    kill_switch_active: bool
    privacy_detector_policy_id: UUID | None = None
    generalization_policy_id: UUID | None = None
    reidentification_policy_id: UUID | None = None
    generation_config_id: UUID | None = None
    cooling_off_policy_id: UUID | None = None
    rescan_policy_id: UUID | None = None
    retention_policy_id: UUID | None = None
    retrieval_policy_id: UUID | None = None
    quota_policy_id: UUID | None = None
    four_eyes_approval_id: UUID | None = None


class ExperienceEligibilityDecision(_Frozen):
    eligible: bool
    available_at: datetime | None
    lifecycle_status: ExperienceLifecycleStatus | None
    reason_codes: tuple[str, ...]
    bound_config_version_id: UUID | None


class ExperienceTransition(_Frozen):
    allowed: bool
    source: ExperienceLifecycleStatus
    target: ExperienceLifecycleStatus
    reason_code: str


class ExperienceCandidateJobRef(_Frozen):
    job_id: UUID
    tenant_id: UUID
    case_id: UUID
    case_version: int = Field(ge=1)
    available_at: datetime
    status: str
    config_version_id: UUID


class ClaimedExperienceCandidateJob(_Frozen):
    job_id: UUID
    tenant_id: UUID
    lease_token: UUID
    lease_expires_at: datetime
    source_snapshot_required: bool
    attempt_no: int = Field(ge=1)


class ClaimedExperienceRescanJob(_Frozen):
    """Lease-bound, content-free reference passed to the rescan worker."""

    rescan_job_id: UUID
    tenant_id: UUID
    version_id: UUID
    policy_version_id: UUID
    trigger_type: str
    lease_owner: str
    lease_token: UUID
    lease_expires_at: datetime
    attempt_no: int = Field(ge=1)
    version: int = Field(ge=1)


class ExperienceRescanAssessmentResult(_Frozen):
    """Scanner output containing hashes and risk labels, never raw Case content."""

    prior_policy_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    new_policy_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    risk_level: PrivacyRiskLevel
    publishable: bool
    reason_codes: tuple[str, ...]
    requires_new_version: bool = False


class SourceSnapshotFreshness(_Frozen):
    current: bool
    reason_codes: tuple[str, ...]
    checked_at: datetime


class MinimizedExperienceInput(_Frozen):
    snapshot_id: UUID
    structured_case_categories: dict[str, str | tuple[str, ...]]
    verified_fact_statements: tuple[str, ...]
    final_outcome_category: str
    necessary_approved_draft_sections: tuple[str, ...]
    compliance_categories: tuple[str, ...]
    historical_policy_refs: tuple[str, ...]


class PrivacyDetectorPolicy(_Frozen):
    policy_version_id: UUID
    deterministic_ruleset_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    local_ner_bundle_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    hard_block_categories: tuple[str, ...]


class PrivacyFinding(_Frozen):
    finding_id: UUID
    category: str
    location_code: str
    severity: PrivacyRiskLevel
    hard_block: bool
    value_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class PrivacyDetectionResult(_Frozen):
    snapshot_id: UUID
    masked_projection: dict[str, object]
    findings: tuple[PrivacyFinding, ...]
    detector_bundle_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    hard_blocked: bool


class GeneralizationPolicy(_Frozen):
    policy_version_id: UUID
    allowed_category_codes: tuple[str, ...]
    date_rules: dict[str, str]
    amount_rules: dict[str, str]
    location_rules: dict[str, str]
    age_rules: dict[str, str]
    rarity_rules: dict[str, str]


class GeneralizedExperienceInput(_Frozen):
    snapshot_id: UUID
    generalized_projection: dict[str, object]
    transformation_codes: tuple[str, ...]
    generalization_policy_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class SanitizedExperienceCandidate(_Frozen):
    version_id: UUID
    structured_content: dict[str, object]
    canonical_search_text: str
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_snapshot_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class ReidentificationPolicy(_Frozen):
    policy_version_id: UUID
    attack_suite_version: str
    population_profile_version: str
    hard_block_levels: tuple[PrivacyRiskLevel, ...]


class ReidentificationAssessment(_Frozen):
    assessment_id: UUID
    risk_level: PrivacyRiskLevel
    attack_reason_codes: tuple[str, ...]
    publishable: bool
    policy_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class FidelityAssessment(_Frozen):
    assessment_id: UUID
    preserved_relationship_codes: tuple[str, ...]
    lost_relationship_codes: tuple[str, ...]
    introduced_claim_codes: tuple[str, ...]
    passed: bool
    policy_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class ExperiencePublicationRef(_Frozen):
    version_id: UUID
    knowledge_approval_id: UUID
    chunk_ids: tuple[UUID, ...]
    index_job_ids: tuple[UUID, ...]
    outbox_event_ids: tuple[UUID, ...]
    lifecycle_status: ExperienceLifecycleStatus


class ExperienceIndexItemRef(_Frozen):
    authoritative_chunk_id: UUID
    entity_id: str
    collection_family: Literal["tenant_experience_chunks"]
    physical_collection: str
    processing_config_version: str
    search_index_job_id: UUID
    reconciliation_id: UUID
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class CurrentCaseExperienceProjection(_Frozen):
    product_category: str
    issue_types: tuple[str, ...]
    generalized_fact_codes: tuple[str, ...]
    generalized_amount_bands: tuple[str, ...]
    relative_time_codes: tuple[str, ...]


class ExperienceRequestFingerprint(_Frozen):
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    key_version: str = Field(min_length=1)
    canonicalization_version: str = Field(min_length=1)


class PrivacyReviewPackage(_Frozen):
    version: ExperienceVersionRef
    sanitized_content: dict[str, object]
    transformation_codes: tuple[str, ...]
    finding_summaries: tuple[str, ...]
    privacy_assessment: PrivacyAssessmentRef
    fidelity_assessment: FidelityAssessment
    source_comparison_projection: dict[str, object]
    pseudonym_deletion_proof: str


class KnowledgeReviewPackage(_Frozen):
    version: ExperienceVersionRef
    sanitized_content: dict[str, object]
    privacy_risk_level: PrivacyRiskLevel
    privacy_approval_id: UUID
    historical_policy_labels: tuple[str, ...]
    applicability_limits: tuple[str, ...]
    quality_check_codes: tuple[str, ...]


class ExperienceSearchRequest(_Frozen):
    product_category: str
    issue_types: tuple[str, ...]
    generalized_fact_codes: tuple[str, ...]
    generalized_amount_bands: tuple[str, ...]
    relative_time_codes: tuple[str, ...]
    task_purpose: ExperienceAgentPurpose
    fingerprint: ExperienceRequestFingerprint | None = None


class ExperienceSearchResultItem(_Frozen):
    version_id: UUID
    rank: int = Field(ge=1)
    relevance_band: str
    similarity_summary: str
    material_difference_summary: str
    outcome_category: str
    historical_policy_context: tuple[str, ...]
    applicability_limits: tuple[str, ...]
    sanitized_text: str = Field(min_length=1)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class ExperienceSearchResult(_Frozen):
    retrieval_bundle_id: UUID
    usage_id: UUID
    result_items: tuple[ExperienceSearchResultItem, ...]
    no_applicable_experience: bool
    degraded: bool
    reason_codes: tuple[str, ...]
