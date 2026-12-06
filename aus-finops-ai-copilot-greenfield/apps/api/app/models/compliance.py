"""Immutable Compliance evaluation and Finding history."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _id(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), default=uuid4, primary_key=primary_key)


class ComplianceEvaluation(Base):
    __tablename__ = "compliance_evaluations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_compliance_evaluation_draft",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_compliance_evaluation_run",
        ),
        UniqueConstraint(
            "tenant_id", "draft_version_id", "attempt_no", name="uq_compliance_evaluation_attempt"
        ),
        UniqueConstraint("tenant_id", "evaluation_id", name="uq_compliance_evaluation_tenant"),
    )
    evaluation_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    basis_snapshot_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    basis_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    ruleset_version: Mapped[str] = mapped_column(String(128), nullable=False)
    model_policy_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    prompt_bundle_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    deterministic_result_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    semantic_result_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluation_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ComplianceFinding(Base):
    __tablename__ = "compliance_findings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "evaluation_id"],
            ["compliance_evaluations.tenant_id", "compliance_evaluations.evaluation_id"],
            name="fk_compliance_finding_evaluation",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_compliance_finding_draft",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "section_id"],
            ["draft_sections.tenant_id", "draft_sections.section_id"],
            name="fk_compliance_finding_section",
        ),
        UniqueConstraint(
            "tenant_id", "evaluation_id", "fingerprint", name="uq_compliance_finding_fingerprint"
        ),
        Index("ix_compliance_findings_tenant_draft", "tenant_id", "draft_version_id"),
    )
    finding_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    evaluation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    section_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    finding_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity_floor: Mapped[str] = mapped_column(String(16), nullable=False)
    final_severity: Mapped[str] = mapped_column(String(16), nullable=False)
    is_blocking: Mapped[bool] = mapped_column(nullable=False)
    is_reviewable: Mapped[bool] = mapped_column(nullable=False)
    is_hard_block: Mapped[bool] = mapped_column(nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    required_action: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_refs_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    origin: Mapped[str] = mapped_column(String(32), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ComplianceFindingEvidence(Base):
    __tablename__ = "compliance_finding_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "finding_id"],
            ["compliance_findings.tenant_id", "compliance_findings.finding_id"],
            name="fk_compliance_finding_evidence_finding",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "case_id", "evidence_id"],
            ["evidence_items.tenant_id", "evidence_items.case_id", "evidence_items.evidence_id"],
            name="fk_compliance_finding_evidence_item",
        ),
        UniqueConstraint(
            "tenant_id", "finding_id", "evidence_id", name="uq_compliance_finding_evidence"
        ),
    )
    finding_evidence_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    finding_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    evidence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    evidence_version: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ComplianceFindingDisposition(Base):
    __tablename__ = "compliance_finding_dispositions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "finding_id"],
            ["compliance_findings.tenant_id", "compliance_findings.finding_id"],
            name="fk_compliance_disposition_finding",
        ),
    )
    disposition_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    finding_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    evaluation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    signed_reason_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    supporting_material_ref: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


def _reject_mutation(*_: object) -> None:
    raise ValueError("Compliance history is immutable")


for _model in (
    ComplianceEvaluation,
    ComplianceFinding,
    ComplianceFindingEvidence,
    ComplianceFindingDisposition,
):
    event.listen(_model, "before_update", _reject_mutation)
    event.listen(_model, "before_delete", _reject_mutation)
