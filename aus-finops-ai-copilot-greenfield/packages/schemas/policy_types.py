"""Stable policy and official-source contracts shared across Plan 04 boundaries."""

from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PolicyCorpusKind(StrEnum):
    TENANT_POLICY = "tenant_policy"
    OFFICIAL_POLICY = "official_policy"


class PolicyApprovalStatus(StrEnum):
    NOT_SUBMITTED = "not_submitted"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class PolicyActivationStatus(StrEnum):
    LEGACY_REFERENCE = "legacy_reference"
    QUARANTINED = "quarantined"
    PROCESSING = "processing"
    PENDING_REVIEW = "pending_review"
    PENDING_INDEX = "pending_index"
    ACTIVE = "active"
    ACTIVATION_FAILED = "activation_failed"
    SUSPENDED = "suspended"
    WITHDRAWN = "withdrawn"
    SUPERSEDED = "superseded"


class OfficialSourceStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REJECTED = "rejected"


class OfficialSnapshotDecision(StrEnum):
    MANUAL_REVIEW_REQUIRED = "manual_review_required"
    APPROVED = "approved"
    REJECTED = "rejected"


class PolicyApplicability(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    product_area: str
    jurisdiction: str
    effective_from: date
    effective_to: date | None = None


class PolicyVersionRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: UUID
    source_id: UUID
    source_version_id: UUID
    approval_status: PolicyApprovalStatus
    activation_status: PolicyActivationStatus
    applicability: PolicyApplicability
    version: int = Field(ge=1)


class OfficialSnapshotRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    snapshot_id: UUID
    scope_kind: Literal["platform"] = "platform"
    source_id: UUID
    source_version_id: UUID
    authority: str
    jurisdiction: str
    snapshot_version: int = Field(ge=1)
    effective_from: date
    effective_to: date | None = None
    approval_status: PolicyApprovalStatus
    activation_status: PolicyActivationStatus
    version: int = Field(ge=1)


class ClaimedOfficialSyncJob(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sync_job_id: UUID
    scope_kind: Literal["platform"] = "platform"
    source_id: UUID
    source_config_version: str
    lease_owner: str
    lease_token: UUID
    lease_expires_at: datetime
    attempt_number: int = Field(ge=1)
    version: int = Field(ge=1)


class SyncClaimRejected(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sync_job_id: UUID
    reason: Literal[
        "not_found",
        "already_claimed",
        "cancelled",
        "terminal",
        "stale_version",
    ]
