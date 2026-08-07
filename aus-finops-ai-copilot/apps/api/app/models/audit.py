"""
AuditLog model — immutable, append-only compliance audit trail.

Design constraints (enforced at application + database level):
- No UPDATE or DELETE operations on this table — ever
- All significant system actions must produce an audit record
- Records include before/after snapshots for state changes
- Tenant-scoped for multi-tenant compliance isolation

This table satisfies AFCA and internal compliance requirements for
auditability of AI-assisted complaint handling decisions.
"""
import uuid
from datetime import datetime

from sqlalchemy import Index, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AuditLog(Base):
    """
    Immutable audit log. Never update or delete records from this table.
    Use append-only inserts exclusively.
    """
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_tenant_occurred", "tenant_id", "occurred_at"),
        Index("ix_audit_logs_object", "object_type", "object_id"),
        Index("ix_audit_logs_actor", "actor_id"),
        Index("ix_audit_logs_action", "action"),
    )

    log_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # None = system
    actor_role: Mapped[str | None] = mapped_column(String(50))
    actor_type: Mapped[str] = mapped_column(String(30), nullable=False, default="system")
    actor_membership_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_roles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    request_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    event_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    data_classification: Mapped[str] = mapped_column(String(30), nullable=False, default="operational")

    # What happened
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    # e.g. case.created | review.submitted | workflow.completed | document.indexed

    # What it happened to
    object_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    object_id: Mapped[str] = mapped_column(String(100), nullable=False)

    # State change snapshots (redacted where necessary)
    before_summary: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    after_summary: Mapped[dict[str, object] | None] = mapped_column(JSONB)

    # Additional context
    metadata_: Mapped[dict[str, object]] = mapped_column("metadata", JSONB, default=dict, nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(100))

    occurred_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default="now()", index=True
    )

    def __repr__(self) -> str:
        return f"<AuditLog {self.action} object={self.object_type}/{self.object_id}>"
