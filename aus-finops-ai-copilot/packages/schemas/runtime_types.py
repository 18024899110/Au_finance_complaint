"""Shared, content-free contracts for the durable conversational runtime."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt


class ConversationStatus(StrEnum):
    ACTIVE = "active"
    CLOSED = "closed"
    ARCHIVED = "archived"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class MessageType(StrEnum):
    INITIAL_ANALYSIS_COMMAND = "initial_analysis_command"
    USER_REQUEST = "user_request"
    ASSISTANT_RESPONSE = "assistant_response"
    SYSTEM_NOTICE = "system_notice"


class TurnType(StrEnum):
    INITIAL_ANALYSIS = "initial_analysis"
    PENDING_CLASSIFICATION = "pending_classification"
    DRAFT_REVISION = "draft_revision"
    CASE_QUESTION = "case_question"
    MIXED_INTENT = "mixed_intent"
    MANUAL_EDIT_VALIDATION = "manual_edit_validation"


class TurnRequestKind(StrEnum):
    INITIAL_ANALYSIS = "initial_analysis"
    USER_MESSAGE = "user_message"
    MANUAL_EDIT_VALIDATION = "manual_edit_validation"


class TurnStatus(StrEnum):
    ACCEPTED = "accepted"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RunStatus(StrEnum):
    QUEUED = "queued"
    LEASED = "leased"
    RUNNING = "running"
    CANCELLING = "cancelling"
    INTERRUPTED = "interrupted"
    AWAITING_HUMAN = "awaiting_human"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RESOURCE_LIMIT_REACHED = "resource_limit_reached"


class OutboxStatus(StrEnum):
    PENDING = "pending"
    LEASED = "leased"
    DISPATCHED = "dispatched"
    DEAD_LETTER = "dead_letter"


class InterruptStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


class EncryptedPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ciphertext: bytes
    nonce: bytes
    key_version: str = Field(min_length=1, max_length=100)
    content_fingerprint: str = Field(min_length=1, max_length=128)


class DomainResultRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    result_type: str = Field(min_length=1, max_length=100)
    result_id: UUID
    result_version: PositiveInt
    content_hash: str | None = None


class PreconditionResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed: bool
    code: str = Field(min_length=1, max_length=100)
    blocking_refs: tuple[DomainResultRef, ...] = ()


class ClaimedRun(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: UUID
    tenant_id: UUID
    case_id: UUID
    conversation_id: UUID
    turn_id: UUID
    attempt_no: PositiveInt
    status: RunStatus
    version: PositiveInt
    lease_owner: str = Field(min_length=1, max_length=200)
    lease_expires_at: datetime
    checkpoint_thread_id: str = Field(min_length=1, max_length=100)


class ClaimRejected(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: UUID
    code: Literal["terminal", "lease_held", "not_dispatchable", "scope_invalid"]


class RuntimeInterruptRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    interrupt_id: UUID
    interrupt_type: str = Field(min_length=1, max_length=100)
    domain_task_type: str = Field(min_length=1, max_length=100)
    domain_task_id: UUID
    version: PositiveInt


class GraphExecutionOutcome(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    outcome: Literal["completed", "failed", "cancelled", "interrupted", "resource_limit_reached"]
    error_code: str | None = None
    interrupt_ref: RuntimeInterruptRef | None = None


class CheckpointSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    thread_id: str = Field(min_length=1, max_length=100)
    checkpoint_id: str = Field(min_length=1, max_length=200)
    current_node_id: str | None = None
    completed_node_ids: tuple[str, ...] = ()
    pending_interrupt_id: UUID | None = None


class OpenInterruptRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    interrupt_type: str = Field(min_length=1, max_length=100)
    domain_task_type: str = Field(min_length=1, max_length=100)
    domain_task_id: UUID
    required_permission: str = Field(min_length=1, max_length=100)


class RunControlResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: UUID
    turn_id: UUID
    run_status: RunStatus
    turn_status: TurnStatus
    version: PositiveInt


class CancellationProbe(Protocol):
    async def raise_if_requested(self, *, run_id: UUID, expected_version: int) -> None:
        """Raise when a durable cancellation request supersedes this execution."""
