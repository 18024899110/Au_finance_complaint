"""Lightweight LangGraph checkpoint state for durable runtime execution."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from packages.schemas.runtime_types import RuntimeInterruptRef, TurnType

_FORBIDDEN_CONTENT_KEYS = frozenset(
    {
        "attachment_text",
        "body",
        "chain_of_thought",
        "complaint_text",
        "content",
        "dense_vector",
        "embedding",
        "embedding_vector",
        "hidden_reasoning",
        "message_body",
        "message_content",
        "ocr_text",
        "prompt",
        "raw_body",
        "raw_text",
        "sparse_vector",
        "tool_output",
        "tool_result",
        "vector",
    }
)


def _reject_raw_content(value: object) -> None:
    if isinstance(value, Mapping):
        for key, nested_value in value.items():
            normalized_key = str(key).lower()
            if normalized_key in _FORBIDDEN_CONTENT_KEYS or normalized_key.endswith("_vector"):
                raise ValueError(f"runtime state cannot contain raw content field: {normalized_key}")
            _reject_raw_content(nested_value)
    elif isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray):
        for nested_value in value:
            _reject_raw_content(nested_value)


class DomainObjectRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    object_type: str = Field(min_length=1, max_length=100)
    object_id: UUID
    version: PositiveInt
    content_hash: str | None = None


class RuntimeRunState(BaseModel):
    """Checkpoint payload with references only, never Case or model text."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1"]
    run_id: UUID
    turn_id: UUID
    conversation_id: UUID
    tenant_id: UUID
    case_id: UUID
    triggering_actor_id: UUID
    turn_request_message_id: UUID
    turn_type: TurnType
    validated_plan_ref: DomainObjectRef | None = None
    current_node_id: str | None = None
    completed_node_ids: tuple[str, ...] = ()
    domain_refs: tuple[DomainObjectRef, ...] = Field(default_factory=tuple)
    budget_snapshot_ref: DomainObjectRef | None = None
    interrupt_ref: RuntimeInterruptRef | None = None
    last_business_event_id: int | None = Field(default=None, ge=0)

    @model_validator(mode="before")
    @classmethod
    def reject_raw_content(cls, value: object) -> object:
        _reject_raw_content(value)
        return value
