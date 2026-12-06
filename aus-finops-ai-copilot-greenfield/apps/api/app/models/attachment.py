"""Authoritative attachment processing records."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base
from packages.schemas.ownership_types import KnowledgeScopeKind


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), default=uuid4, primary_key=primary_key)


class CaseAttachment(Base):
    __tablename__ = "case_attachments"
    attachment_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    current_source_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    pending_source_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    processing_status: Mapped[str] = mapped_column(String(32), default="uploaded")
    lifecycle_status: Mapped[str] = mapped_column(String(32), default="active")
    encrypted_display_metadata_ref: Mapped[str | None] = mapped_column(String(512))
    authoritative_bytes: Mapped[int | None] = mapped_column(BigInteger)
    authoritative_page_count: Mapped[int | None] = mapped_column(Integer)
    extraction_quality: Mapped[str | None] = mapped_column(String(32))
    client_request_id: Mapped[str] = mapped_column(String(128))
    failure_code: Mapped[str | None] = mapped_column(String(64))
    warning_codes: Mapped[list[str]] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class AttachmentUploadReservation(Base):
    """Durable admission reservation before an untrusted upload reaches object storage."""

    __tablename__ = "attachment_upload_reservations"
    upload_reservation_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    client_request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    attachment_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    processing_job_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    reserved_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actual_bytes: Mapped[int | None] = mapped_column(BigInteger)
    storage_key: Mapped[str | None] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(32), default="reserved")
    failure_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class SourcePage(Base):
    __tablename__ = "source_pages"
    page_id: Mapped[UUID] = _uuid(primary_key=True)
    scope_kind: Mapped[str] = mapped_column(String(16), default=KnowledgeScopeKind.TENANT.value)
    tenant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer)
    canonical_text: Mapped[str] = mapped_column(Text)
    search_text: Mapped[str] = mapped_column(Text)
    canonical_text_hash: Mapped[str] = mapped_column(String(64))
    search_text_hash: Mapped[str] = mapped_column(String(64))
    quality: Mapped[str] = mapped_column(String(32))
    score: Mapped[float | None]
    ocr_engine: Mapped[str | None] = mapped_column(String(128))
    ocr_engine_version: Mapped[str | None] = mapped_column(String(128))
    preprocessing_config_version: Mapped[str | None] = mapped_column(String(128))
    processing_manifest_ref: Mapped[str | None] = mapped_column(String(512))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    structure_locator: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SourceChunk(Base):
    __tablename__ = "source_chunks"
    chunk_id: Mapped[UUID] = _uuid(primary_key=True)
    scope_kind: Mapped[str] = mapped_column(String(16), default=KnowledgeScopeKind.TENANT.value)
    tenant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    chunk_kind: Mapped[str] = mapped_column(String(16))
    parent_chunk_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    ordinal: Mapped[int] = mapped_column(Integer)
    canonical_text: Mapped[str] = mapped_column(Text)
    search_text: Mapped[str] = mapped_column(Text)
    canonical_text_hash: Mapped[str] = mapped_column(String(64))
    search_text_hash: Mapped[str] = mapped_column(String(64))
    token_count: Mapped[int] = mapped_column(Integer)
    first_page_number: Mapped[int] = mapped_column(Integer)
    last_page_number: Mapped[int] = mapped_column(Integer)
    locator: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    extraction_quality: Mapped[str] = mapped_column(String(32))
    chunk_config_version: Mapped[str] = mapped_column(String(128))
    search_projection_config_version: Mapped[str] = mapped_column(String(128))
    lifecycle_status: Mapped[str] = mapped_column(String(32), default="active")
    index_visibility: Mapped[str] = mapped_column(String(32), default="staged")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SourceChunkRelation(Base):
    __tablename__ = "source_chunk_relations"
    relation_id: Mapped[UUID] = _uuid(primary_key=True)
    scope_kind: Mapped[str] = mapped_column(String(16), default=KnowledgeScopeKind.TENANT.value)
    tenant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    from_chunk_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    to_chunk_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    relation_type: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AttachmentProcessingJob(Base):
    __tablename__ = "attachment_processing_jobs"
    processing_job_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    attachment_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    current_stage: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), default="pending")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    error_code: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class AttachmentProcessingAttempt(Base):
    __tablename__ = "attachment_processing_attempts"
    attempt_id: Mapped[UUID] = _uuid(primary_key=True)
    processing_job_id: Mapped[UUID] = mapped_column(ForeignKey("attachment_processing_jobs.processing_job_id"))
    attempt_number: Mapped[int] = mapped_column(Integer)
    worker_id: Mapped[str] = mapped_column(String(128))
    outcome: Mapped[str] = mapped_column(String(32))
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AttachmentSafetyFinding(Base):
    __tablename__ = "attachment_safety_findings"
    finding_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    finding_type: Mapped[str] = mapped_column(String(64))
    location: Mapped[str | None] = mapped_column(String(256))
    detector_version: Mapped[str] = mapped_column(String(128))
    reviewability: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(32))
    content_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AttachmentQuarantineReview(Base):
    __tablename__ = "attachment_quarantine_reviews"
    quarantine_review_id: Mapped[UUID] = _uuid(primary_key=True)
    approval_request_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    requester_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reviewer_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    disposition: Mapped[str] = mapped_column(String(32))
    signed_reason: Mapped[str] = mapped_column(Text)
    safe_preview_view_proof: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
