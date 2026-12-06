"""Typed, untrusted Evidence proposals and controlled source references."""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt


class EvidenceSourceKind(StrEnum):
    CASE_FIELD = "case_field"
    ATTACHMENT = "attachment"
    HUMAN_ATTESTATION = "human_attestation"
    INTERNAL_POLICY = "internal_policy"
    OFFICIAL_REGULATOR = "official_regulator"
    FUTURE_STRUCTURED_SYSTEM = "future_structured_system"


class EvidenceSourceRole(StrEnum):
    CUSTOMER = "customer"
    CASE_HANDLER = "case_handler"
    CASE_FIELD = "case_field"
    ATTACHMENT = "attachment"
    STRUCTURED_SYSTEM = "structured_system"
    INTERNAL_POLICY = "internal_policy"
    OFFICIAL_REGULATOR = "official_regulator"


class EvidenceClaimType(StrEnum):
    FACT_CLAIM = "fact_claim"
    ASSERTION = "assertion"
    INFERENCE = "inference"
    POLICY_RULE = "policy_rule"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    DISPUTED = "disputed"


class Materiality(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class EvidenceLifecycleStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"


class EvidenceRelationType(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    DERIVED_FROM = "derived_from"
    SUPERSEDES = "supersedes"
    DUPLICATES = "duplicates"


class EvidenceLocator(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_number: PositiveInt | None = None
    paragraph_number: PositiveInt | None = None
    table_number: PositiveInt | None = None
    row_number: PositiveInt | None = None
    column_number: PositiveInt | None = None
    field_name: str | None = None
    bounding_boxes: tuple[tuple[float, float, float, float], ...] = Field(default_factory=tuple)


class ProposedEvidenceItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    client_ref: str
    source_id: UUID
    source_version_id: UUID
    statement: str
    claim_type: EvidenceClaimType
    verification_status_proposal: VerificationStatus
    materiality_proposal: Materiality
    locator: EvidenceLocator
    valid_from: datetime | None = None
    valid_to: datetime | None = None


class ProposedEvidenceRelation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    relation_type: EvidenceRelationType
    from_client_ref: str | None = None
    from_evidence_id: UUID | None = None
    to_client_ref: str | None = None
    to_evidence_id: UUID | None = None
    reason_code: str
    confidence: float | None = Field(default=None, ge=0, le=1)


class ProposedEvidenceChangeSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["1"]
    proposal_id: UUID
    items: tuple[ProposedEvidenceItem, ...]
    relations: tuple[ProposedEvidenceRelation, ...] = Field(default_factory=tuple)
