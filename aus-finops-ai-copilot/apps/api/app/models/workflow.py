"""
WorkflowRun and WorkflowStep models — LangGraph execution persistence.

WorkflowRun   — one execution of the complaint analysis graph per case trigger
WorkflowStep  — one node execution within a run (ordered, with input/output snapshots)

These records power the Audit / Run Trace View in the frontend
and provide the ground truth for LangSmith comparison.
"""
import uuid

# New runtime writes use Conversation, Turn, and AgentRun models; this module is legacy-only.
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.case import Case


class WorkflowRun(Base, TimestampMixin):
    __tablename__ = "workflow_runs"
    __table_args__ = (
        Index("ix_workflow_runs_case", "case_id"),
        Index("ix_workflow_runs_tenant_status", "tenant_id", "status"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.case_id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    triggered_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    # Run lifecycle
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="queued", index=True
        # queued | running | awaiting_review | completed | failed | cancelled
    )
    current_node: Mapped[str | None] = mapped_column(String(100))
    started_at: Mapped[datetime | None] = mapped_column()
    completed_at: Mapped[datetime | None] = mapped_column()

    # AI outputs (summary — full state in workflow_steps)
    risk_flags: Mapped[list[str] | None] = mapped_column(ARRAY(String))
    review_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    final_status: Mapped[str | None] = mapped_column(String(50))
    error_message: Mapped[str | None] = mapped_column(Text)

    # LangSmith trace reference
    langsmith_run_id: Mapped[str | None] = mapped_column(String(100))
    langsmith_trace_url: Mapped[str | None] = mapped_column(String(500))

    # Full workflow state snapshot (last known state)
    state_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    # Relationships
    case: Mapped["Case"] = relationship("Case", back_populates="workflow_runs")
    steps: Mapped[list["WorkflowStep"]] = relationship(
        "WorkflowStep", back_populates="run", order_by="WorkflowStep.step_order"
    )

    def __repr__(self) -> str:
        return f"<WorkflowRun {self.run_id} case={self.case_id} status={self.status}>"


class WorkflowStep(Base):
    """One node execution within a workflow run."""
    __tablename__ = "workflow_steps"
    __table_args__ = (
        Index("ix_workflow_steps_run_order", "run_id", "step_order"),
    )

    step_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    node_name: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
        # pending | running | completed | failed | skipped
    )

    # Input/output snapshots (partial state diffs, not full state)
    input_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    output_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    # Tool calls made within this node
    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)

    started_at: Mapped[datetime | None] = mapped_column()
    completed_at: Mapped[datetime | None] = mapped_column()
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)

    # Relationships
    run: Mapped["WorkflowRun"] = relationship("WorkflowRun", back_populates="steps")

    def __repr__(self) -> str:
        return f"<WorkflowStep {self.node_name} order={self.step_order} status={self.status}>"
