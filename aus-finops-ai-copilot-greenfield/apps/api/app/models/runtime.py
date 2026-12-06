"""Append-only runtime records that are separate from mutable Run lease state."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


class RunEvent(Base):
    """A safe business event; ``event_id`` is the durable SSE reconnect cursor."""

    __tablename__ = "run_events"
    __table_args__ = (
        UniqueConstraint("event_key", name="uq_run_event_key"),
        Index("ix_run_events_tenant_run_cursor", "tenant_id", "run_id", "event_id"),
        Index("ix_run_events_run_cursor", "run_id", "event_id"),
    )

    event_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    event_uuid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), default=uuid4, unique=True, nullable=False)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    case_id: Mapped[UUID] = mapped_column(ForeignKey("cases.case_id"), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.conversation_id"), nullable=False
    )
    turn_id: Mapped[UUID] = mapped_column(ForeignKey("conversation_turns.turn_id"), nullable=False)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.run_id"), nullable=False)
    event_key: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1")
    visibility: Mapped[str] = mapped_column(String(32), nullable=False, default="case_workspace")
    payload: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


def _reject_run_event_mutation(*_: object) -> None:
    raise ValueError("Run events are append-only")


event.listen(RunEvent, "before_update", _reject_run_event_mutation)
event.listen(RunEvent, "before_delete", _reject_run_event_mutation)
