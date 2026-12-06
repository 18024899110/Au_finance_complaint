"""Authoritative tenant-policy identity and version metadata.

Policy body remains in the governed Evidence source-version record. These mappings retain only
the immutable references and lifecycle metadata needed to govern its use.
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), default=uuid4, primary_key=primary_key)


class TenantPolicy(Base):
    __tablename__ = "tenant_policies"

    policy_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    product_area: Mapped[str] = mapped_column(String(128), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(32), nullable=False)
    current_policy_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    pending_policy_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class TenantPolicyVersion(Base):
    __tablename__ = "tenant_policy_versions"

    policy_version_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    policy_id: Mapped[UUID] = mapped_column(ForeignKey("tenant_policies.policy_id"), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False)
    activation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    approval_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    source_manifest_ref: Mapped[str | None] = mapped_column(String(512))
    processing_config_version: Mapped[str | None] = mapped_column(String(128))
    chunk_config_version: Mapped[str | None] = mapped_column(String(128))
    supersedes_policy_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PolicyVersionLifecycleState(Base):
    """CAS-protected current state derived from immutable lifecycle events."""

    __tablename__ = "policy_version_lifecycle_states"

    policy_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant_policy_versions.policy_version_id"), primary_key=True
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    policy_id: Mapped[UUID] = mapped_column(ForeignKey("tenant_policies.policy_id"), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False)
    activation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class PolicyVersionLifecycleEvent(Base):
    """Append-only policy version transition record."""

    __tablename__ = "policy_version_lifecycle_events"

    event_id: Mapped[UUID] = _uuid(primary_key=True)
    policy_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant_policy_versions.policy_version_id"), nullable=False
    )
    event_number: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False)
    activation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class TenantPolicyUploadReservation(Base):
    __tablename__ = "tenant_policy_upload_reservations"

    upload_reservation_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    client_request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    product_area: Mapped[str] = mapped_column(String(128), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    submitted_mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    reserved_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actual_bytes: Mapped[int | None] = mapped_column(BigInteger)
    storage_key: Mapped[str | None] = mapped_column(String(512))
    processing_job_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="reserved")
    failure_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class TenantPolicyProcessingJob(Base):
    __tablename__ = "tenant_policy_processing_jobs"

    processing_job_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    policy_id: Mapped[UUID] = mapped_column(ForeignKey("tenant_policies.policy_id"), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    current_stage: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    error_code: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
