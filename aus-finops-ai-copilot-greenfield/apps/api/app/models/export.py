"""Operational export jobs and immutable artifact/download history."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKeyConstraint, Index, Integer, String, Uuid, event
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now(UTC)


def _id(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), default=uuid4, primary_key=primary_key)


class ExportJob(Base):
    __tablename__ = "export_jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_export_job_draft",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "approval_decision_id"],
            ["draft_approval_decisions.tenant_id", "draft_approval_decisions.decision_id"],
            name="fk_export_job_approval",
        ),
        Index("ix_export_jobs_watchdog", "status", "lease_expires_at", "available_at"),
    )
    export_job_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_decision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    format: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    idempotency_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_no: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class ExportAttempt(Base):
    __tablename__ = "export_attempts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "export_job_id"],
            ["export_jobs.tenant_id", "export_jobs.export_job_id"],
            name="fk_export_attempt_job",
        ),
    )
    export_attempt_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    export_job_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    renderer_version: Mapped[str] = mapped_column(String(128), nullable=False)
    renderer_config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExportArtifact(Base):
    __tablename__ = "export_artifacts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "export_job_id"],
            ["export_jobs.tenant_id", "export_jobs.export_job_id"],
            name="fk_export_artifact_job",
        ),
    )
    artifact_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    export_job_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_decision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    format: Mapped[str] = mapped_column(String(16), nullable=False)
    object_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    renderer_version: Mapped[str] = mapped_column(String(128), nullable=False)
    template_version: Mapped[str] = mapped_column(String(128), nullable=False)
    font_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExportDownloadGrant(Base):
    __tablename__ = "export_download_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "artifact_id"],
            ["export_artifacts.tenant_id", "export_artifacts.artifact_id"],
            name="fk_export_grant_artifact",
        ),
    )
    grant_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    artifact_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    approval_decision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class ExportDownloadReceipt(Base):
    __tablename__ = "export_download_receipts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "artifact_id"],
            ["export_artifacts.tenant_id", "export_artifacts.artifact_id"],
            name="fk_export_receipt_artifact",
        ),
    )
    receipt_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    artifact_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    authorization_proof_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


def _reject_mutation(*_: object) -> None:
    raise ValueError("Export history is immutable")


for _model in (ExportAttempt, ExportArtifact, ExportDownloadReceipt):
    event.listen(_model, "before_update", _reject_mutation)
    event.listen(_model, "before_delete", _reject_mutation)
