"""Strict Draft, Citation, and export contracts shared across Plan 06 boundaries."""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _DraftContract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DraftOrigin(StrEnum):
    AGENT_GENERATED = "agent_generated"
    HUMAN_EDITED = "human_edited"
    REPAIRED = "repaired"


class DraftLifecycleStatus(StrEnum):
    GENERATED = "generated"
    VALIDATING = "validating"
    REQUIRES_HUMAN_REVIEW = "requires_human_review"
    PASSED = "passed"
    APPROVAL_PENDING = "approval_pending"
    APPROVED = "approved"
    BLOCKED = "blocked"
    SUPERSEDED = "superseded"


class CitationRole(StrEnum):
    FACT = "fact"
    POLICY = "policy"


class ExportFormat(StrEnum):
    DOCX = "docx"
    PDF = "pdf"


class ExportJobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    RETRY_PENDING = "retry_pending"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


class DraftVersionRef(_DraftContract):
    draft_version_id: UUID
    version_no: int = Field(ge=1)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    state_version: int = Field(ge=1)


class DraftBasisSnapshotRef(_DraftContract):
    snapshot_id: UUID
    snapshot_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    case_version: int = Field(ge=1)
    fact_evidence_count: int = Field(ge=0)
    policy_evidence_count: int = Field(ge=0)


class BasisFreshnessResult(_DraftContract):
    fresh: bool
    reason_codes: tuple[str, ...]
    current_case_version: int = Field(ge=1)
    changed_evidence_ids: tuple[UUID, ...]


class DraftSectionView(_DraftContract):
    section_id: UUID
    section_key: str = Field(min_length=1)
    ordinal: int = Field(ge=1)
    heading_key: str = Field(min_length=1)
    text: str = Field(min_length=1)
    text_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class DraftContentCapabilities(_DraftContract):
    can_copy: bool
    can_download: bool
    can_export: bool
    denial_reason_codes: tuple[str, ...]


class DraftView(_DraftContract):
    version: DraftVersionRef
    origin: DraftOrigin
    parent_version_id: UUID | None
    basis: DraftBasisSnapshotRef
    sections: tuple[DraftSectionView, ...]
    capabilities: DraftContentCapabilities


class ManualSectionInput(_DraftContract):
    section_key: str = Field(min_length=1)
    heading_key: str = Field(min_length=1)
    text: str = Field(min_length=1)


class DraftCitationSetRef(_DraftContract):
    citation_set_id: UUID
    draft_version_id: UUID
    operation_id: UUID
    citation_count: int = Field(ge=0)
    set_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class CitationValidationResult(_DraftContract):
    complete: bool
    citation_set_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    required_claim_count: int = Field(ge=0)
    cited_claim_count: int = Field(ge=0)
    finding_codes: tuple[str, ...]


class DraftApprovalSubmissionRef(_DraftContract):
    submission_id: UUID
    draft_version_id: UUID
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    compliance_evaluation_id: UUID


class DraftApprovalDecisionRef(_DraftContract):
    decision_id: UUID
    submission_id: UUID
    decision: Literal["approve", "reject", "request_revision"]
    effective: bool


class ExportEligibilityProof(_DraftContract):
    draft_version_id: UUID
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    approval_decision_id: UUID
    compliance_evaluation_id: UUID
    basis_snapshot_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    proof_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class ExportJobRef(_DraftContract):
    export_job_id: UUID
    status: ExportJobStatus
    format: ExportFormat
    version: int = Field(ge=1)


class ClaimedExportJob(_DraftContract):
    export_job_id: UUID
    draft_version_id: UUID
    format: ExportFormat
    lease_token: UUID
    attempt_no: int = Field(ge=1)
    eligibility_proof: ExportEligibilityProof


class ApprovedCopyPayload(_DraftContract):
    """A controlled response DTO. It is never valid Run State or audit content."""

    draft_version_id: UUID
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    canonical_content: str = Field(min_length=1)
    audit_receipt_id: UUID


class ShortLivedDownloadGrant(_DraftContract):
    grant_id: UUID
    plaintext_grant: str = Field(min_length=1)
    expires_at: datetime


class DeliveryDestination(_DraftContract):
    destination_type: str = Field(min_length=1)
    opaque_destination_ref: str = Field(min_length=1)


class DeliveryReceipt(_DraftContract):
    receipt_id: UUID
    status: Literal["delivered", "not_configured", "failed"]
