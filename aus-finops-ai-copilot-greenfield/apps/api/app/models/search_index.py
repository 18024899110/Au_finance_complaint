"""Durable index work; Celery results are never authoritative."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base
from packages.schemas.ownership_types import KnowledgeScopeKind


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), default=uuid4, primary_key=primary_key)


class SearchIndexJob(Base):
    __tablename__ = "search_index_jobs"
    job_id: Mapped[UUID] = _uuid(primary_key=True)
    scope_kind: Mapped[str] = mapped_column(String(16), default=KnowledgeScopeKind.TENANT.value)
    tenant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    operation: Mapped[str] = mapped_column(String(32))
    collection_family: Mapped[str] = mapped_column(String(64))
    physical_collection: Mapped[str] = mapped_column(String(256))
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    chunk_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    expected_content_hash: Mapped[str] = mapped_column(String(64))
    embedding_config_version: Mapped[str] = mapped_column(String(128))
    retrieval_config_version: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default="pending")
    idempotency_key: Mapped[str] = mapped_column(String(64))
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class SearchIndexJobAttempt(Base):
    __tablename__ = "search_index_job_attempts"
    attempt_id: Mapped[UUID] = _uuid(primary_key=True)
    job_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer)
    worker_id: Mapped[str] = mapped_column(String(128))
    outcome: Mapped[str] = mapped_column(String(32))
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SearchIndexVerification(Base):
    """Strong primary-key readback proof for one completed indexing operation."""

    __tablename__ = "search_index_verifications"
    verification_id: Mapped[UUID] = _uuid(primary_key=True)
    job_id: Mapped[UUID] = mapped_column(ForeignKey("search_index_jobs.job_id"), nullable=False)
    scope_kind: Mapped[str] = mapped_column(String(16), default=KnowledgeScopeKind.TENANT.value)
    tenant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    physical_collection: Mapped[str] = mapped_column(String(256), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    expected_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_identity_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_projection_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    consistency_level: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    observed_metadata: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SourceIndexManifest(Base):
    __tablename__ = "source_index_manifests"
    manifest_id: Mapped[UUID] = _uuid(primary_key=True)
    scope_kind: Mapped[str] = mapped_column(String(16), default=KnowledgeScopeKind.TENANT.value)
    tenant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    expected_child_count: Mapped[int] = mapped_column(Integer)
    aggregate_identity_hash: Mapped[str] = mapped_column(String(64))
    aggregate_content_hash: Mapped[str] = mapped_column(String(64))
    collection_family: Mapped[str] = mapped_column(String(64))
    physical_collection: Mapped[str] = mapped_column(String(256))
    embedding_config_version: Mapped[str] = mapped_column(String(128))
    retrieval_config_version: Mapped[str] = mapped_column(String(128))
    staged_verified_count: Mapped[int] = mapped_column(Integer, default=0)
    searchable_verified_count: Mapped[int] = mapped_column(Integer, default=0)
    reconciliation_status: Mapped[str] = mapped_column(String(32), default="pending")
    proof_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
