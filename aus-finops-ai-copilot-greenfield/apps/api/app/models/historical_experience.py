"""PostgreSQL business truth for tenant historical experience."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), primary_key=primary_key, default=uuid4)


class HistoricalCaseExperience(Base):
    __tablename__ = "historical_case_experiences"
    __table_args__ = (Index("ix_experiences_tenant_status", "tenant_id", "lifecycle_status"),)

    experience_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_case_relation_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    current_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    pending_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lifecycle_status: Mapped[str] = mapped_column(String(40), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class ExperienceVersion(Base):
    __tablename__ = "experience_versions"
    __table_args__ = (
        Index("ix_experience_versions_tenant_status", "tenant_id", "lifecycle_status"),
        Index("ix_experience_versions_experience_number", "experience_id", "version_no", unique=True),
        Index("ix_experience_versions_content_hash", "experience_id", "content_hash", unique=True),
    )

    version_id: Mapped[UUID] = _uuid(primary_key=True)
    experience_id: Mapped[UUID] = mapped_column(
        ForeignKey("historical_case_experiences.experience_id"), nullable=False
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(40), nullable=False)
    source_snapshot_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    structured_content: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    canonical_search_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    detector_bundle_hash: Mapped[str | None] = mapped_column(String(64))
    generalization_policy_hash: Mapped[str | None] = mapped_column(String(64))
    fidelity_result_hash: Mapped[str | None] = mapped_column(String(64))
    parent_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceSourceSnapshot(Base):
    __tablename__ = "experience_source_snapshots"
    snapshot_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_case_relation_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    source_case_version: Mapped[int] = mapped_column(Integer, nullable=False)
    approved_draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    compliance_evaluation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    approval_decision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    minimized_projection: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceCandidateJob(Base):
    __tablename__ = "experience_candidate_jobs"
    __table_args__ = (
        Index("ix_experience_candidate_jobs_dispatch", "tenant_id", "status", "available_at"),
        Index(
            "uq_experience_candidate_source_config",
            "tenant_id",
            "source_case_relation_ref",
            "source_case_version",
            "config_version_id",
            unique=True,
        ),
    )

    job_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    source_case_relation_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    source_case_version: Mapped[int] = mapped_column(Integer, nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    config_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class ExperienceApproval(Base):
    __tablename__ = "experience_approvals"
    __table_args__ = (
        Index("ix_experience_approvals_tenant_version", "tenant_id", "version_id"),
        UniqueConstraint("version_id", "stage", name="uq_experience_approval_version_stage"),
    )

    approval_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("experience_versions.version_id"), nullable=False)
    stage: Mapped[str] = mapped_column(String(16), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceVersionLifecycleState(Base):
    """CAS-protected current lifecycle projection; immutable events remain the history."""

    __tablename__ = "experience_version_lifecycle_states"
    __table_args__ = (Index("ix_experience_lifecycle_tenant_status", "tenant_id", "lifecycle_status"),)

    version_id: Mapped[UUID] = mapped_column(
        ForeignKey("experience_versions.version_id"), primary_key=True
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    experience_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(40), nullable=False)
    privacy_approval_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    knowledge_approval_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    privacy_assessment_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    state_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class ExperienceLifecycleEvent(Base):
    __tablename__ = "experience_lifecycle_events"
    event_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    experience_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    from_status: Mapped[str | None] = mapped_column(String(40))
    to_status: Mapped[str] = mapped_column(String(40), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_metadata: Mapped[dict[str, object]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceChunk(Base):
    __tablename__ = "experience_chunks"
    chunk_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("experience_versions.version_id"), nullable=False)
    parent_chunk_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    chunk_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    sanitized_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    index_visibility: Mapped[str] = mapped_column(String(16), nullable=False, default="staged")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceIndexItem(Base):
    __tablename__ = "experience_index_items"
    index_item_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("experience_versions.version_id"), nullable=False)
    chunk_id: Mapped[UUID] = mapped_column(ForeignKey("experience_chunks.chunk_id"), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    collection_family: Mapped[str] = mapped_column(String(64), nullable=False)
    physical_collection: Mapped[str] = mapped_column(String(256), nullable=False)
    processing_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    search_index_job_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    reconciliation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
