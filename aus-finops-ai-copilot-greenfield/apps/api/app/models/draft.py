"""Immutable Draft content and CAS lifecycle projections."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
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


class DraftTemplateVersion(Base):
    __tablename__ = "draft_template_versions"
    __table_args__ = (
        UniqueConstraint("template_key", "version_no", name="uq_draft_template_version"),
    )

    template_version_id: Mapped[UUID] = _id(primary_key=True)
    template_key: Mapped[str] = mapped_column(String(128), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    section_contract: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    rendering_config_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    rendering_config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DraftBasisSnapshot(Base):
    __tablename__ = "draft_basis_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.case_id"],
            name="fk_draft_basis_case",
        ),
        UniqueConstraint("tenant_id", "snapshot_hash", name="uq_draft_basis_snapshot_hash"),
        Index("ix_draft_basis_tenant_case", "tenant_id", "case_id"),
    )

    snapshot_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_version: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    fact_evidence_count: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_evidence_count: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_applicability_signature: Mapped[str] = mapped_column(String(64), nullable=False)
    configuration_bundle_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_bundle_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    model_policy_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DraftBasisItem(Base):
    __tablename__ = "draft_basis_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "snapshot_id"],
            ["draft_basis_snapshots.tenant_id", "draft_basis_snapshots.snapshot_id"],
            name="fk_draft_basis_item_snapshot",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "case_id", "evidence_id"],
            ["evidence_items.tenant_id", "evidence_items.case_id", "evidence_items.evidence_id"],
            name="fk_draft_basis_item_evidence",
        ),
        UniqueConstraint(
            "tenant_id",
            "snapshot_id",
            "evidence_id",
            "citation_role",
            name="uq_draft_basis_item_evidence_role",
        ),
    )

    basis_item_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    evidence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    evidence_version: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    citation_role: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DraftVersion(Base):
    __tablename__ = "draft_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.case_id"],
            name="fk_draft_version_case",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "conversation_id"],
            ["conversations.tenant_id", "conversations.conversation_id"],
            name="fk_draft_version_conversation",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_draft_version_run",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "basis_snapshot_id"],
            ["draft_basis_snapshots.tenant_id", "draft_basis_snapshots.snapshot_id"],
            name="fk_draft_version_basis",
        ),
        UniqueConstraint("tenant_id", "case_id", "version_no", name="uq_draft_version_case_number"),
        UniqueConstraint(
            "tenant_id", "creation_operation_id", name="uq_draft_version_creation_operation"
        ),
        UniqueConstraint("tenant_id", "draft_version_id", name="uq_draft_version_tenant"),
        Index("ix_draft_versions_tenant_case", "tenant_id", "case_id", "version_no"),
    )

    draft_version_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    parent_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    origin: Mapped[str] = mapped_column(String(32), nullable=False)
    template_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("draft_template_versions.template_version_id"), nullable=False
    )
    canonical_content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    basis_snapshot_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    basis_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    human_content_author_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    creation_operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DraftSection(Base):
    __tablename__ = "draft_sections"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_section_version",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "source_parent_section_id"],
            ["draft_sections.tenant_id", "draft_sections.section_id"],
            name="fk_draft_section_parent",
        ),
        UniqueConstraint(
            "tenant_id", "draft_version_id", "section_key", name="uq_draft_section_key"
        ),
        UniqueConstraint(
            "tenant_id", "draft_version_id", "ordinal", name="uq_draft_section_ordinal"
        ),
    )

    section_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    section_key: Mapped[str] = mapped_column(String(64), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    heading_key: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_text: Mapped[str] = mapped_column(Text, nullable=False)
    text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    build_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    source_parent_section_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DraftVersionState(Base):
    __tablename__ = "draft_version_states"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_state_version",
        ),
    )

    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(32), nullable=False)
    latest_compliance_evaluation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    state_version: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class DraftVersionEvent(Base):
    __tablename__ = "draft_version_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_event_version",
        ),
        Index("ix_draft_events_tenant_version", "tenant_id", "draft_version_id"),
    )

    event_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    safe_metadata: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


def _reject_mutation(*_: object) -> None:
    raise ValueError("Draft history is immutable")


for _model in (
    DraftTemplateVersion,
    DraftBasisSnapshot,
    DraftBasisItem,
    DraftVersion,
    DraftSection,
    DraftVersionEvent,
):
    event.listen(_model, "before_update", _reject_mutation)
    event.listen(_model, "before_delete", _reject_mutation)
