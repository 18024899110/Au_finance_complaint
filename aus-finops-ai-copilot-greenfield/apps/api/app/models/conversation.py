from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base
from packages.schemas.ownership_types import KnowledgeScopeKind


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid_column(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), primary_key=primary_key, default=uuid4)


class ConversationStatus(StrEnum):
    ACTIVE = "active"
    CLOSED = "closed"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class TurnStatus(StrEnum):
    ACCEPTED = "accepted"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    AWAITING_HUMAN = "awaiting_human"
    RESOURCE_LIMIT_REACHED = "resource_limit_reached"


class AgentRunStatus(StrEnum):
    QUEUED = "queued"
    LEASED = "leased"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"
    AWAITING_HUMAN = "awaiting_human"
    RESOURCE_LIMIT_REACHED = "resource_limit_reached"


class OutboxStatus(StrEnum):
    PENDING = "pending"
    DISPATCHING = "dispatching"
    DISPATCHED = "dispatched"
    RETRY_PENDING = "retry_pending"
    FAILED = "failed"


class RunOperationStatus(StrEnum):
    COMPLETED = "completed"


class Case(Base):
    __tablename__ = "cases"
    __table_args__ = (Index("ix_cases_tenant", "tenant_id"),)

    case_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    technical_state: Mapped[str] = mapped_column(String(32), default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("case_id", name="uq_conversation_case"),
        CheckConstraint("is_primary", name="ck_conversation_is_primary"),
        Index("ix_conversations_tenant_case", "tenant_id", "case_id"),
    )

    conversation_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    case_id: Mapped[UUID] = mapped_column(ForeignKey("cases.case_id"), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(32), default=ConversationStatus.ACTIVE)
    active_turn_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    summary_cursor: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence_no", name="uq_message_sequence"),
        Index("ix_messages_conversation_sequence", "conversation_id", "sequence_no"),
    )

    message_id: Mapped[UUID] = _uuid_column(primary_key=True)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.conversation_id"), nullable=False
    )
    turn_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    content_key_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    message_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    @classmethod
    def from_protected_content(
        cls,
        *,
        conversation_id: UUID,
        turn_id: UUID | None,
        role: MessageRole,
        content_ciphertext: str,
        content_key_ref: str,
        content_hash: str,
        message_type: str,
        created_by: UUID | None,
        sequence_no: int,
    ) -> ConversationMessage:
        return cls(
            conversation_id=conversation_id,
            turn_id=turn_id,
            role=role.value,
            content_ciphertext=content_ciphertext,
            content_key_ref=content_key_ref,
            message_type=message_type,
            created_by=created_by,
            sequence_no=sequence_no,
            content_hash=content_hash,
        )


class ConversationTurn(Base):
    __tablename__ = "conversation_turns"
    __table_args__ = (
        UniqueConstraint("conversation_id", "idempotency_key", name="uq_turn_idempotency"),
        Index(
            "uq_active_turn_per_conversation",
            "conversation_id",
            unique=True,
            postgresql_where=text("status IN ('accepted', 'running', 'cancelling')"),
            sqlite_where=text("status IN ('accepted', 'running', 'cancelling')"),
        ),
        Index("ix_turns_conversation_created", "conversation_id", "created_at"),
    )

    turn_id: Mapped[UUID] = _uuid_column(primary_key=True)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.conversation_id"), nullable=False
    )
    user_message_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversation_messages.message_id"), nullable=False
    )
    turn_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=TurnStatus.ACCEPTED)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terminal_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("turn_id", "attempt_no", name="uq_agent_run_attempt"),
        UniqueConstraint("tenant_id", "run_id", name="uq_agent_run_tenant_run"),
        Index("ix_agent_runs_turn", "turn_id"),
        Index("ix_agent_runs_status", "status"),
    )

    run_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    case_id: Mapped[UUID] = mapped_column(ForeignKey("cases.case_id"), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.conversation_id"), nullable=False
    )
    turn_id: Mapped[UUID] = mapped_column(ForeignKey("conversation_turns.turn_id"), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=AgentRunStatus.QUEUED)
    plan: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    current_node: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    recovery_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    recovery_lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    checkpoint_thread_id: Mapped[str] = mapped_column(String(128), nullable=False)
    budget_snapshot: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    validated_plan_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    runtime_configuration_bundle_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    budget_account_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    terminal_result_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    terminal_result_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    terminal_result_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)


class RunOperation(Base):
    """Immutable record of a graph-node domain operation committed by a Run."""

    __tablename__ = "run_operations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_run_operations_tenant_run",
        ),
        UniqueConstraint("run_id", "node_id", "operation_key", name="uq_run_operation_identity"),
        CheckConstraint("status = 'completed'", name="ck_run_operation_completed"),
        Index("ix_run_operations_tenant_run", "tenant_id", "run_id"),
    )

    operation_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    node_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=RunOperationStatus.COMPLETED)
    result_type: Mapped[str] = mapped_column(String(64), nullable=False)
    result_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    result_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_outbox_idempotency"),
        Index("ix_outbox_status_created", "status", "created_at"),
    )

    outbox_event_id: Mapped[UUID] = _uuid_column(primary_key=True)
    scope_kind: Mapped[str] = mapped_column(String(16), default=KnowledgeScopeKind.TENANT.value)
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.tenant_id"))
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    reference_type: Mapped[str] = mapped_column(String(64), nullable=False)
    reference_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    routing_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=OutboxStatus.PENDING)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dispatch_attempts: Mapped[int] = mapped_column(Integer, default=0)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dispatch_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


def _reject_message_mutation(*_: object) -> None:
    raise ValueError("Conversation messages are append-only")


def _reject_run_operation_mutation(*_: object) -> None:
    raise ValueError("Run operations are immutable")


event.listen(ConversationMessage, "before_update", _reject_message_mutation)
event.listen(ConversationMessage, "before_delete", _reject_message_mutation)
event.listen(RunOperation, "before_update", _reject_run_operation_mutation)
event.listen(RunOperation, "before_delete", _reject_run_operation_mutation)
