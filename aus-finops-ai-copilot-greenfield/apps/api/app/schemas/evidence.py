"""Authorized Evidence Ledger API projections and commands."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class EvidenceProjection(BaseModel):
    model_config = ConfigDict(frozen=True)

    evidence_id: UUID
    source_id: UUID
    source_version_id: UUID
    statement: str
    claim_type: str
    verification_status: str
    extraction_quality: str | None
    materiality: str
    lifecycle_status: str
    locator: dict[str, object]
    valid_from: datetime | None
    valid_to: datetime | None
    created_at: datetime
    source_view_receipt_id: UUID | None = None


class EvidenceListResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    evidence: tuple[EvidenceProjection, ...]


class CreateAttestationRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_view_receipt_id: UUID
    external_system_category: str = Field(min_length=1, max_length=64)
    external_reference: str = Field(min_length=1, max_length=128)
    signed_statement: str = Field(min_length=1)
    signed_reason: str = Field(min_length=1)


class AttestationResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    attestation_id: UUID
    attestation_evidence_id: UUID
