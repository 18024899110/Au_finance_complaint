"""Immutable privacy assessments and safe finding summaries."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), primary_key=primary_key, default=uuid4)


class ExperiencePrivacyAssessment(Base):
    __tablename__ = "experience_privacy_assessments"
    assessment_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("experience_versions.version_id"), nullable=False)
    detector_bundle_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    generalization_policy_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    residual_scan_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    fidelity_result_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reidentification_policy_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    publishable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    finding_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExperiencePrivacyFinding(Base):
    __tablename__ = "experience_privacy_findings"
    finding_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    assessment_id: Mapped[UUID] = mapped_column(ForeignKey("experience_privacy_assessments.assessment_id"), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    location_code: Mapped[str] = mapped_column(String(128), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    hard_block: Mapped[bool] = mapped_column(Boolean, nullable=False)
    value_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    detector_version: Mapped[str] = mapped_column(String(128), nullable=False)
    finding_metadata: Mapped[dict[str, object]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
