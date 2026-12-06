"""PostgreSQL Evidence Ledger models."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base
from packages.schemas.ownership_types import KnowledgeScopeKind


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), default=uuid4, primary_key=primary_key)


class EvidenceSource(Base):
    __tablename__ = "evidence_sources"
    source_id: Mapped[UUID] = _uuid(primary_key=True)
    scope_kind: Mapped[str] = mapped_column(String(16), default=KnowledgeScopeKind.TENANT.value)
    tenant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    source_kind: Mapped[str] = mapped_column(String(32))
    source_role: Mapped[str] = mapped_column(String(32))
    current_source_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lifecycle_status: Mapped[str] = mapped_column(String(32), default="active")
    created_by_type: Mapped[str] = mapped_column(String(32))
    created_by_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class EvidenceSourceVersion(Base):
    __tablename__ = "evidence_source_versions"
    source_version_id: Mapped[UUID] = _uuid(primary_key=True)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    scope_kind: Mapped[str] = mapped_column(String(16), default=KnowledgeScopeKind.TENANT.value)
    tenant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    version_number: Mapped[int] = mapped_column(Integer)
    raw_storage_ref: Mapped[str | None] = mapped_column(String(512))
    sanitized_storage_ref: Mapped[str | None] = mapped_column(String(512))
    submitted_mime_type: Mapped[str | None] = mapped_column(String(128))
    detected_mime_type: Mapped[str | None] = mapped_column(String(128))
    original_checksum: Mapped[str | None] = mapped_column(String(64))
    sanitized_checksum: Mapped[str | None] = mapped_column(String(64))
    page_count: Mapped[int | None] = mapped_column(Integer)
    processing_status: Mapped[str] = mapped_column(String(32))
    extraction_quality: Mapped[str | None] = mapped_column(String(32))
    processing_config_version: Mapped[str | None] = mapped_column(String(128))
    supersedes_source_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class EvidenceItem(Base):
    __tablename__ = "evidence_items"
    evidence_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    statement: Mapped[str] = mapped_column(Text)
    claim_type: Mapped[str] = mapped_column(String(32))
    verification_status: Mapped[str] = mapped_column(String(32))
    extraction_quality: Mapped[str | None] = mapped_column(String(32))
    materiality: Mapped[str] = mapped_column(String(32))
    lifecycle_status: Mapped[str] = mapped_column(String(32), default="active")
    locator: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_type: Mapped[str] = mapped_column(String(32))
    created_by_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    content_hash: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class EvidenceRelation(Base):
    __tablename__ = "evidence_relations"
    relation_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    from_evidence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    to_evidence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    relation_type: Mapped[str] = mapped_column(String(32))
    reason_code: Mapped[str] = mapped_column(String(64))
    confidence: Mapped[float | None]
    created_by_type: Mapped[str] = mapped_column(String(32))
    created_by_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class EvidenceEvent(Base):
    """Append-only lifecycle record for a single Evidence item."""

    __tablename__ = "evidence_events"
    event_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    evidence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    proposal_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    event_type: Mapped[str] = mapped_column(String(32))
    reason_code: Mapped[str] = mapped_column(String(64))
    created_by_type: Mapped[str] = mapped_column(String(32))
    created_by_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class EvidenceSourceViewReceipt(Base):
    """Immutable proof that a reviewer viewed one exact Evidence source version."""

    __tablename__ = "evidence_source_view_receipts"
    source_view_receipt_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    viewer_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    viewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class HumanAttestation(Base):
    """Append-only external-system verification that supports, but never replaces, an assertion."""

    __tablename__ = "human_attestations"
    attestation_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    target_evidence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    attestation_evidence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_view_receipt_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    attester_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    external_system_category: Mapped[str] = mapped_column(String(64))
    external_reference: Mapped[str] = mapped_column(String(128))
    signed_statement: Mapped[str] = mapped_column(Text)
    signed_reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DraftCitation(Base):
    __tablename__ = "draft_citations"
    citation_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # ``draft_version_ref`` is retained only for the pre-Plan-06 expansion shape. New rows use
    # the tenant-leading Draft/Section references below and are validated by the database trigger.
    draft_version_ref: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    section_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    claim_hash: Mapped[str] = mapped_column(String(64))
    span_hash: Mapped[str] = mapped_column(String(64))
    claim_start_offset: Mapped[int | None] = mapped_column(Integer)
    claim_end_offset: Mapped[int | None] = mapped_column(Integer)
    evidence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    evidence_version: Mapped[int | None] = mapped_column(Integer)
    evidence_content_hash: Mapped[str | None] = mapped_column(String(64))
    citation_role: Mapped[str] = mapped_column(String(32))
    validation_operation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
