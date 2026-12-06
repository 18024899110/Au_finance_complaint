"""Append-only operational records for candidate processing and privacy governance."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), primary_key=primary_key, default=uuid4)


class ExperienceSourceSnapshotItem(Base):
    __tablename__ = "experience_source_snapshot_items"
    snapshot_item_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(ForeignKey("experience_source_snapshots.snapshot_id"), nullable=False)
    item_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    referenced_object_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    referenced_version: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceCandidateAttempt(Base):
    __tablename__ = "experience_candidate_attempts"
    attempt_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    job_id: Mapped[UUID] = mapped_column(ForeignKey("experience_candidate_jobs.job_id"), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceTransformSummary(Base):
    __tablename__ = "experience_transform_summaries"
    transform_summary_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("experience_versions.version_id"), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    rationale_code: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceExclusion(Base):
    __tablename__ = "experience_exclusions"
    exclusion_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    experience_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    source_case_relation_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    source_case_version: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(128), nullable=False)
    risk_level: Mapped[str | None] = mapped_column(String(16))
    policy_ref: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceRescanJob(Base):
    __tablename__ = "experience_rescan_jobs"
    __table_args__ = (Index("ix_experience_rescan_dispatch", "tenant_id", "status", "available_at"),)

    rescan_job_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("experience_versions.version_id"), nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class ExperienceRescanAssessment(Base):
    __tablename__ = "experience_rescan_assessments"
    rescan_assessment_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    rescan_job_id: Mapped[UUID] = mapped_column(ForeignKey("experience_rescan_jobs.rescan_job_id"), nullable=False)
    prior_policy_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    new_policy_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    publishable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class TenantExperienceFeatureConfig(Base):
    __tablename__ = "tenant_experience_feature_configs"
    __table_args__ = (Index("ix_tenant_experience_config", "tenant_id", "config_version_id", unique=True),)

    feature_config_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    config_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    evaluation_report_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    evaluation_report_hash: Mapped[str | None] = mapped_column(String(64))
    configuration_hash: Mapped[str | None] = mapped_column(String(64))
    approval_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    operation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    kill_switch_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    privacy_detector_policy_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    generalization_policy_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    reidentification_policy_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    generation_config_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    cooling_off_policy_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    rescan_policy_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    retention_policy_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    retrieval_policy_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    quota_policy_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    four_eyes_approval_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="created")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperiencePseudonymCleanupReceipt(Base):
    __tablename__ = "experience_pseudonym_cleanup_receipts"
    cleanup_receipt_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    map_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, unique=True)
    job_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    deletion_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    ciphertext_deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    wrapped_key_destroyed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    proof_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
