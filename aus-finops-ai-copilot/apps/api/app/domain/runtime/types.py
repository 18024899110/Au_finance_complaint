"""API-domain runtime DTOs and service ports."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from packages.schemas.runtime_state import RuntimeRunState
from packages.schemas.runtime_types import (
    CancellationProbe,
    ClaimedRun,
    ConversationStatus,
    GraphExecutionOutcome,
    PreconditionResult,
    TurnRequestKind,
)
from pydantic import BaseModel, ConfigDict, NonNegativeInt, PositiveInt

from app.security.types import AuthorizedActor


class TurnAcceptedResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: UUID
    turn_id: UUID
    run_id: UUID
    event_cursor: NonNegativeInt
    duplicate_request: bool


class ConversationRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: UUID
    case_id: UUID
    version: PositiveInt


class ConversationResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: UUID
    case_id: UUID
    status: ConversationStatus
    active_turn_id: UUID | None
    summary_cursor: NonNegativeInt
    version: PositiveInt


class TurnStartPrecondition(Protocol):
    async def check(
        self,
        *,
        actor: AuthorizedActor,
        case_id: UUID,
        case_version: int,
        request_kind: TurnRequestKind,
    ) -> PreconditionResult:
        """Return the deterministic gate result before a Turn is accepted."""


class GraphExecutionPort(Protocol):
    async def execute(
        self,
        *,
        claimed_run: ClaimedRun,
        initial_state: RuntimeRunState,
        thread_id: str,
        cancellation: CancellationProbe,
    ) -> GraphExecutionOutcome:
        """Execute one claimed Run without accepting untrusted business input."""
