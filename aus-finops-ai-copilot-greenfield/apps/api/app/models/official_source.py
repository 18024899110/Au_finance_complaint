"""Metadata-only governance records for approved official policy sources."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), default=uuid4, primary_key=primary_key)


class OfficialSourceAllowlist(Base):
    __tablename__ = "official_source_allowlists"

    source_id: Mapped[UUID] = _uuid(primary_key=True)
    authority: Mapped[str] = mapped_column(String(256), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(32), nullable=False)
    current_allowlist_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    pending_allowlist_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    current_snapshot_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    pending_snapshot_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class OfficialSourceAllowlistVersion(Base):
    __tablename__ = "official_source_allowlist_versions"

    allowlist_version_id: Mapped[UUID] = _uuid(primary_key=True)
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("official_source_allowlists.source_id"), nullable=False
    )
    https_origin: Mapped[str] = mapped_column(String(512), nullable=False)
    allowed_path_prefixes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    entrypoint_url: Mapped[str | None] = mapped_column(String(2048))
    redirect_policy: Mapped[str] = mapped_column(String(32), nullable=False)
    expected_content_types: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    sync_schedule_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    proposal_request_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    approval_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    previous_allowlist_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class OfficialSourceSyncJob(Base):
    __tablename__ = "official_source_sync_jobs"
    __table_args__ = (
        Index(
            "uq_official_sync_active_source_config",
            "source_id",
            "source_config_version",
            unique=True,
            postgresql_where=text("status IN ('pending', 'retry_pending', 'processing')"),
            sqlite_where=text("status IN ('pending', 'retry_pending', 'processing')"),
        ),
    )

    sync_job_id: Mapped[UUID] = _uuid(primary_key=True)
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("official_source_allowlists.source_id"), nullable=False
    )
    source_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class OfficialSourceSyncAttempt(Base):
    __tablename__ = "official_source_sync_attempts"
    __table_args__ = (
        UniqueConstraint("sync_job_id", "attempt_number", "outcome", name="uq_official_sync_attempt_outcome"),
    )

    sync_attempt_id: Mapped[UUID] = _uuid(primary_key=True)
    sync_job_id: Mapped[UUID] = mapped_column(
        ForeignKey("official_source_sync_jobs.sync_job_id"), nullable=False
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    metadata_json: Mapped[dict[str, object]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class OfficialSourceConditionalValidator(Base):
    """Latest opaque HTTP validators for one approved official-source configuration.

    The ETag is encrypted by a Worker-only key before it reaches this table. Receipts, audit
    records, API responses, and ordinary application processes receive only its HMAC fingerprint.
    """

    __tablename__ = "official_source_conditional_validators"
    __table_args__ = (
        UniqueConstraint("source_id", "source_config_version", name="uq_official_source_validator"),
        CheckConstraint(
            "(etag_ciphertext IS NULL AND etag_key_ref IS NULL AND etag_fingerprint IS NULL) OR "
            "(etag_ciphertext IS NOT NULL AND etag_key_ref IS NOT NULL AND etag_fingerprint IS NOT NULL)",
            name="ck_official_source_validator_etag_fields",
        ),
    )

    validator_id: Mapped[UUID] = _uuid(primary_key=True)
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("official_source_allowlists.source_id"), nullable=False
    )
    source_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    etag_ciphertext: Mapped[str | None] = mapped_column(String(2048))
    etag_key_ref: Mapped[str | None] = mapped_column(String(256))
    etag_fingerprint: Mapped[str | None] = mapped_column(String(64))
    last_modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class OfficialSyncReceipt(Base):
    __tablename__ = "official_sync_receipts"
    __table_args__ = (
        CheckConstraint(
            "(result_kind = 'not_modified' AND content_hash IS NULL) OR "
            "(result_kind <> 'not_modified' AND content_hash IS NOT NULL)",
            name="ck_official_sync_receipt_content_hash",
        ),
        UniqueConstraint("sync_job_id", "attempt_number", name="uq_official_sync_receipt_attempt"),
    )

    receipt_id: Mapped[UUID] = _uuid(primary_key=True)
    sync_job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("official_source_sync_jobs.sync_job_id")
    )
    attempt_number: Mapped[int | None] = mapped_column(Integer)
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("official_source_allowlists.source_id"), nullable=False
    )
    source_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    final_canonical_url: Mapped[str | None] = mapped_column(String(2048))
    response_metadata: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    result_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    safety_manifest_ref: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class OfficialSnapshot(Base):
    """Immutable official-content identity and source-version reference.

    Approval and activation progress live in ``OfficialSnapshotLifecycleState`` so a later
    decision never overwrites the snapshot that was actually reviewed.
    """

    __tablename__ = "official_snapshots"

    snapshot_id: Mapped[UUID] = _uuid(primary_key=True)
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("official_source_allowlists.source_id"), nullable=False
    )
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    authority: Mapped[str] = mapped_column(String(256), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_version: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    sanitized_object_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    diff_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False)
    activation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    approval_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    supersedes_snapshot_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class OfficialSnapshotLifecycleState(Base):
    """CAS-protected state projection derived from immutable snapshot events."""

    __tablename__ = "official_snapshot_lifecycle_states"

    snapshot_id: Mapped[UUID] = mapped_column(
        ForeignKey("official_snapshots.snapshot_id"), primary_key=True
    )
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("official_source_allowlists.source_id"), nullable=False
    )
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False)
    activation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class OfficialSnapshotLifecycleEvent(Base):
    """Append-only decision and activation history for an official snapshot."""

    __tablename__ = "official_snapshot_lifecycle_events"

    event_id: Mapped[UUID] = _uuid(primary_key=True)
    snapshot_id: Mapped[UUID] = mapped_column(
        ForeignKey("official_snapshots.snapshot_id"), nullable=False
    )
    event_number: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False)
    activation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class OfficialSnapshotDiff(Base):
    __tablename__ = "official_snapshot_diffs"

    diff_id: Mapped[UUID] = _uuid(primary_key=True)
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("official_source_allowlists.source_id"), nullable=False
    )
    old_snapshot_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    new_snapshot_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    structural_change_summary: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    safety_findings: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    review_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
