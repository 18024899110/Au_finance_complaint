"""Workflow run schemas."""
import uuid
from datetime import datetime
from typing import Literal, Any
from pydantic import BaseModel

WorkflowStatus = Literal[
    "queued", "running", "awaiting_review", "completed", "failed", "cancelled"
]


class WorkflowStepResponse(BaseModel):
    step_id: uuid.UUID
    run_id: uuid.UUID
    node_name: str
    status: Literal["pending", "running", "completed", "failed", "skipped"]
    input_summary: dict | None
    output_summary: dict | None
    tool_calls: list[dict]
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    error: str | None
    model_config = {"from_attributes": True}


class WorkflowRunResponse(BaseModel):
    run_id: uuid.UUID
    case_id: uuid.UUID
    status: WorkflowStatus
    triggered_by: uuid.UUID
    started_at: datetime | None
    completed_at: datetime | None
    current_node: str | None
    langsmith_trace_url: str | None
    risk_flags: list[str]
    review_required: bool
    error_message: str | None
    state_snapshot: dict[str, Any] | None = None
    model_config = {"from_attributes": True}
