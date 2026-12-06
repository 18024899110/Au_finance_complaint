"""Shared, reference-safe input-router contracts."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from packages.schemas.agent_types import TurnIntent


class TurnRequestKind(StrEnum):
    INITIAL_COMMAND = "initial_command"
    QUESTION = "question"
    REVISION = "revision"
    MANUAL_EDIT = "manual_edit"
    FACT_CLAIM = "fact_claim"
    MIXED = "mixed"


class InputRouterFeatures(BaseModel):
    """Metadata-only input classification; this never carries request or document text."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    request_kind: TurnRequestKind
    candidate_intents: tuple[TurnIntent, ...]
    contains_question: bool
    contains_revision_request: bool
    contains_possible_fact_claim: bool
    manual_edit_ref: UUID | None
