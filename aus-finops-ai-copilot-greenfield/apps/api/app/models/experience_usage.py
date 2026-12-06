"""Tenant-scoped usage receipts without raw queries or customer PII."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


class ExperienceUsage(Base):
    __tablename__ = "experience_usage"
    usage_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    retrieval_bundle_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    request_signature: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    returned_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    adopted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    degraded: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceUsageItem(Base):
    __tablename__ = "experience_usage_items"
    usage_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    usage_id: Mapped[UUID] = mapped_column(ForeignKey("experience_usage.usage_id"), nullable=False)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("experience_versions.version_id"), nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    relevance_band: Mapped[str] = mapped_column(String(32), nullable=False)
    adopted: Mapped[bool] = mapped_column(default=False, nullable=False)
    affected_draft: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperienceUsageAdoption(Base):
    """Immutable receipt that an Agent used a returned experience in a Draft or answer."""

    __tablename__ = "experience_usage_adoptions"
    __table_args__ = (
        Index(
            "uq_experience_usage_adoptions_operation_version",
            "tenant_id",
            "operation_id",
            "version_id",
            unique=True,
        ),
    )

    adoption_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    usage_id: Mapped[UUID] = mapped_column(ForeignKey("experience_usage.usage_id"), nullable=False)
    usage_item_id: Mapped[UUID] = mapped_column(
        ForeignKey("experience_usage_items.usage_item_id"), nullable=False
    )
    version_id: Mapped[UUID] = mapped_column(ForeignKey("experience_versions.version_id"), nullable=False)
    draft_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
