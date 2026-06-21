"""
Case and CaseEvent models — complaint case lifecycle.

Case stores the core complaint record.
CaseEvent is the append-only timeline (every status change, AI output, review action).
"""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean, Enum as SAEnum, ForeignKey, Index,
    Numeric, String, Text
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, TenantMixin

if TYPE_CHECKING:
    from app.models.tenant import Tenant
    from app.models.workflow import WorkflowRun
    from app.models.review import ReviewTask


class Case(Base, TimestampMixin, TenantMixin):
    __tablename__ = "cases"
    __table_args__ = (
        Index("ix_cases_tenant_status", "tenant_id", "status"),
        Index("ix_cases_tenant_priority", "tenant_id", "priority"),
        Index("ix_cases_tenant_created", "tenant_id", "created_at"),
    )

    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.tenant_id"), nullable=False, index=True
    )

    # ── Core complaint fields ─────────────────────────────────────────────────
    complaint_text: Mapped[str] = mapped_column(Text, nullable=False)
    complaint_channel: Mapped[str] = mapped_column(
        SAEnum(
            "email", "phone", "web_form", "branch",
            "social_media", "afca", "other",
            name="complaint_channel_enum",
        ),
        nullable=False,
    )
    product_area: Mapped[str] = mapped_column(
        SAEnum(
            "home_loan", "personal_loan", "credit_card",
            "transaction_account", "savings_account", "term_deposit",
            "superannuation", "insurance", "investment", "other",
            name="product_area_enum",
        ),
        nullable=False,
    )

    # ── Status and priority ───────────────────────────────────────────────────
    status: Mapped[str] = mapped_column(
        SAEnum(
            "open", "in_triage", "awaiting_review",
            "under_review", "escalated", "resolved", "closed",
            name="case_status_enum",
        ),
        nullable=False,
        default="open",
        index=True,
    )
    priority: Mapped[str] = mapped_column(
        SAEnum("low", "medium", "high", "critical", name="case_priority_enum"),
        nullable=False,
        default="medium",
        index=True,
    )

    # ── Customer identifiers (masked in logs/traces) ───────────────────────────
    customer_ref: Mapped[str | None] = mapped_column(String(100))

    # ── Risk indicators ───────────────────────────────────────────────────────
    is_vulnerable_customer: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_hardship_related: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # ── AI classification output (written back after workflow) ────────────────
    classification_category: Mapped[str | None] = mapped_column(String(100))
    classification_confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    risk_score: Mapped[float | None] = mapped_column(Numeric(4, 3))
    risk_flags: Mapped[dict | None] = mapped_column(JSONB)          # list of RiskFlag dicts
    review_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # ── Assignment ────────────────────────────────────────────────────────────
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    current_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    # ── Flexible metadata ─────────────────────────────────────────────────────
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict, nullable=False)

    # ── Relationships ─────────────────────────────────────────────────────────
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="cases")
    events: Mapped[list["CaseEvent"]] = relationship(
        "CaseEvent", back_populates="case", order_by="CaseEvent.occurred_at"
    )
    workflow_runs: Mapped[list["WorkflowRun"]] = relationship(
        "WorkflowRun", back_populates="case"
    )
    review_tasks: Mapped[list["ReviewTask"]] = relationship(
        "ReviewTask", back_populates="case"
    )

    def __repr__(self) -> str:
        return f"<Case {self.case_id} status={self.status} priority={self.priority}>"


class CaseEvent(Base):
    """
    Append-only timeline of everything that happens to a case.
    Never updated or deleted — only inserted.
    """
    __tablename__ = "case_events"
    __table_args__ = (
        Index("ix_case_events_case_occurred", "case_id", "occurred_at"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.case_id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default="now()",
    )

    # Relationships
    case: Mapped["Case"] = relationship("Case", back_populates="events")

    def __repr__(self) -> str:
        return f"<CaseEvent {self.event_type} case={self.case_id}>"
