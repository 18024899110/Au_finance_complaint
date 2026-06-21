"""
ReviewTask model — human review queue entry.

Created by the risk guardrail node when review_required=True.
Reviewer actions (approve/reject/request_redraft/escalate) are recorded here
and trigger further workflow state transitions.

One review task per workflow run. If a redraft is requested, a new run
is triggered and a new review task created.
"""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.case import Case


class ReviewTask(Base, TimestampMixin):
    __tablename__ = "review_tasks"
    __table_args__ = (
        Index("ix_review_tasks_tenant_status", "tenant_id", "status"),
        Index("ix_review_tasks_case", "case_id"),
    )

    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.case_id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)

    # Task state
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
        # pending | in_review | completed | escalated
    )

    # Why review was triggered
    risk_flags: Mapped[list | None] = mapped_column(ARRAY(String))
    escalation_reason: Mapped[str | None] = mapped_column(Text)

    # Reviewer decision
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str | None] = mapped_column(
        String(30)
        # approve | reject | request_redraft | escalate
    )
    comment: Mapped[str | None] = mapped_column(Text)
    # Edited draft text (if reviewer modified the AI draft before approving)
    edited_draft: Mapped[str | None] = mapped_column(Text)
    actioned_at: Mapped[datetime | None] = mapped_column()

    # Relationships
    case: Mapped["Case"] = relationship("Case", back_populates="review_tasks")

    def __repr__(self) -> str:
        return f"<ReviewTask {self.task_id} case={self.case_id} status={self.status}>"
