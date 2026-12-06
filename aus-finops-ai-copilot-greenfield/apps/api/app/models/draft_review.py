"""Human review, approval, and invalidation records for immutable Drafts."""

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
    inspect,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _id(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), default=uuid4, primary_key=primary_key)


class DraftReviewTask(Base):
    __tablename__ = "draft_review_tasks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_review_task_draft",
        ),
        UniqueConstraint("tenant_id", "task_id", name="uq_draft_review_task_tenant"),
        Index("ix_draft_review_tasks_tenant_assignee", "tenant_id", "assigned_to"),
    )
    task_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    task_type: Mapped[str] = mapped_column(String(32), nullable=False)
    domain_target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    domain_target_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    assigned_to: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DraftReviewTaskState(Base):
    __tablename__ = "draft_review_task_states"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["draft_review_tasks.tenant_id", "draft_review_tasks.task_id"],
            name="fk_draft_review_task_state_task",
        ),
    )
    task_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    task_type: Mapped[str] = mapped_column(String(32), nullable=False)
    domain_target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    domain_target_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class DraftReviewTaskEvent(Base):
    __tablename__ = "draft_review_task_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["draft_review_tasks.tenant_id", "draft_review_tasks.task_id"],
            name="fk_draft_review_task_event_task",
        ),
        Index("ix_draft_review_task_events_tenant_task", "tenant_id", "task_id"),
    )
    event_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    task_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DraftApprovalSubmission(Base):
    __tablename__ = "draft_approval_submissions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_submission_draft",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "compliance_evaluation_id"],
            ["compliance_evaluations.tenant_id", "compliance_evaluations.evaluation_id"],
            name="fk_draft_submission_evaluation",
        ),
        UniqueConstraint("tenant_id", "submission_id", name="uq_draft_submission_tenant"),
    )
    submission_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    compliance_evaluation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    basis_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    submitted_by_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    signed_reason_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DraftApprovalDecision(Base):
    __tablename__ = "draft_approval_decisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "submission_id"],
            ["draft_approval_submissions.tenant_id", "draft_approval_submissions.submission_id"],
            name="fk_draft_decision_submission",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_decision_draft",
        ),
        UniqueConstraint("tenant_id", "submission_id", name="uq_draft_decision_submission"),
    )
    decision_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    submission_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    draft_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    compliance_evaluation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    basis_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    signed_reason_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DraftApprovalInvalidation(Base):
    __tablename__ = "draft_approval_invalidations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "decision_id"],
            ["draft_approval_decisions.tenant_id", "draft_approval_decisions.decision_id"],
            name="fk_draft_invalidation_decision",
        ),
        UniqueConstraint(
            "tenant_id",
            "decision_id",
            "dependency_type",
            "dependency_id",
            "dependency_version",
            "source_operation_id",
            name="uq_draft_invalidation_source_operation",
        ),
    )
    invalidation_id: Mapped[UUID] = _id(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    dependency_type: Mapped[str] = mapped_column(String(64), nullable=False)
    dependency_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    dependency_version: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    source_operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


def _reject_mutation(*_: object) -> None:
    raise ValueError("Draft review history is immutable")


def _reject_task_identity_mutation(_: object, __: object, target: DraftReviewTask) -> None:
    """The assignment is a current projection; all task target fields stay immutable."""

    changed = {
        attribute.key
        for attribute in inspect(target).attrs
        if attribute.history.has_changes()
    }
    if changed - {"assigned_to"}:
        raise ValueError("Draft review task identity is immutable")


for _model in (
    DraftReviewTaskEvent,
    DraftApprovalSubmission,
    DraftApprovalDecision,
    DraftApprovalInvalidation,
):
    event.listen(_model, "before_update", _reject_mutation)
    event.listen(_model, "before_delete", _reject_mutation)

event.listen(DraftReviewTask, "before_update", _reject_task_identity_mutation)
event.listen(DraftReviewTask, "before_delete", _reject_mutation)
