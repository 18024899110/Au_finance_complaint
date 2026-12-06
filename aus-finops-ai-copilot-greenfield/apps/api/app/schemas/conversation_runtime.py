"""Public, non-sensitive projections for the Conversation runtime API."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _RuntimeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StartConversationRequest(_RuntimeRequest):
    """The initial command for a Case Conversation.

    Runtime execution is currently disabled, but keeping the contract explicit prevents clients
    from supplying actor, tenant, Case, or Run identifiers in the message body.
    """

    message: str = Field(min_length=1)


class CreateTurnRequest(_RuntimeRequest):
    message: str = Field(min_length=1)
    turn_type: Literal[
        "initial_analysis",
        "pending_classification",
        "draft_revision",
        "case_question",
        "mixed_intent",
        "manual_draft_validation",
    ]


class ConversationResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    conversation_id: UUID
    case_id: UUID
    status: str
    active_turn_id: UUID | None
    active_run_id: UUID | None = None
    active_run_status: str | None = None
    summary_cursor: int = Field(ge=0)
    version: int = Field(ge=1)


class RunResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: UUID
    conversation_id: UUID
    turn_id: UUID
    status: str
    attempt_no: int = Field(ge=1)
    version: int = Field(ge=1)


class RuntimeUnavailableResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: Literal["runtime_not_enabled"] = "runtime_not_enabled"
    message: Literal["Conversation runtime execution is not enabled."] = (
        "Conversation runtime execution is not enabled."
    )


class LegacyCaseReadOnlyResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: Literal["legacy_case_read_only"] = "legacy_case_read_only"
    message: Literal["Closed legacy Cases are read-only."] = "Closed legacy Cases are read-only."


class AttachmentRunBlockerResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    attachment_id: UUID
    processing_status: str


class AttachmentRunGateResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: Literal["attachment_preconditions_failed"] = "attachment_preconditions_failed"
    blockers: tuple[AttachmentRunBlockerResponse, ...]
