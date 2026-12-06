"""Safe, business-level SSE event schemas.

Payloads intentionally contain no source text, prompts, tool output or diagnostics.  The UI can
show a state change without receiving data that should remain in the authorised Case workspace.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RunEventType(StrEnum):
    RUN_QUEUED = "run_queued"
    RUN_STARTED = "run_started"
    AGENT_STEP_STARTED = "agent_step_started"
    AGENT_STEP_COMPLETED = "agent_step_completed"
    DRAFT_VERSION_CREATED = "draft_version_created"
    COMPLIANCE_COMPLETED = "compliance_completed"
    HUMAN_REVIEW_REQUIRED = "human_review_required"
    RUN_CANCELLING = "run_cancelling"
    RUN_CANCELLED = "run_cancelled"
    RESOURCE_LIMIT_REACHED = "resource_limit_reached"
    RUN_FAILED = "run_failed"
    RUN_COMPLETED = "run_completed"
    EXPORT_QUEUED = "export_queued"
    EXPORT_COMPLETED = "export_completed"
    EXPORT_FAILED = "export_failed"


_FORBIDDEN_PAYLOAD_KEY_PARTS = frozenset(
    {
        "prompt",
        "query",
        "tool_output",
        "stack",
        "trace",
        "secret",
        "document",
        "complaint",
        "vector",
        "reasoning",
        "thought",
        "content",
        "body",
    }
)


class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class QueuedPayload(_Payload):
    attempt_no: Annotated[int, Field(ge=1)]


class NodePayload(_Payload):
    node_id: Annotated[str, Field(min_length=1, max_length=64)]


class OutcomePayload(_Payload):
    code: Annotated[str, Field(min_length=1, max_length=64)] | None = None


class VersionPayload(_Payload):
    version: Annotated[int, Field(ge=1)]


class ExportPayload(_Payload):
    export_job_id: Annotated[str, Field(min_length=36, max_length=36)]


class RunEventInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_type: RunEventType
    payload: dict[str, object]
    visibility: Literal["case_workspace"] = "case_workspace"

    @model_validator(mode="after")
    def reject_sensitive_payload(self) -> RunEventInput:
        _reject_forbidden_keys(self.payload)
        return self

    def validated_payload(self) -> _Payload:
        payload_type = _payload_type_for(self.event_type)
        return payload_type.model_validate(self.payload)


def _payload_type_for(event_type: RunEventType) -> type[_Payload]:
    if event_type is RunEventType.RUN_QUEUED:
        return QueuedPayload
    if event_type in {RunEventType.AGENT_STEP_STARTED, RunEventType.AGENT_STEP_COMPLETED}:
        return NodePayload
    if event_type in {RunEventType.DRAFT_VERSION_CREATED, RunEventType.COMPLIANCE_COMPLETED}:
        return VersionPayload
    if event_type in {
        RunEventType.EXPORT_QUEUED,
        RunEventType.EXPORT_COMPLETED,
        RunEventType.EXPORT_FAILED,
    }:
        return ExportPayload
    return OutcomePayload


def _reject_forbidden_keys(value: object) -> None:
    if isinstance(value, dict):
        for key, nested in value.items():
            lowered = str(key).lower()
            if any(part in lowered for part in _FORBIDDEN_PAYLOAD_KEY_PARTS):
                raise ValueError("Run event payload contains a prohibited data field")
            _reject_forbidden_keys(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_forbidden_keys(nested)
