"""Review task schemas."""
import uuid
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

ReviewAction = Literal["approve", "reject", "request_redraft", "escalate"]
ReviewStatus = Literal["pending", "in_review", "completed", "escalated"]


class ReviewActionRequest(BaseModel):
    action: ReviewAction
    comment: str | None = Field(None, max_length=5000)
    edited_draft: str | None = None


class ReviewTaskResponse(BaseModel):
    task_id: uuid.UUID
    case_id: uuid.UUID
    run_id: uuid.UUID
    status: ReviewStatus
    action: ReviewAction | None
    reviewer_id: uuid.UUID | None
    comment: str | None
    risk_flags: list[str]
    escalation_reason: str | None
    created_at: datetime
    updated_at: datetime
    model_config = {"from_attributes": True}


class ReviewListResponse(BaseModel):
    items: list[ReviewTaskResponse]
    total: int
    page: int
    page_size: int
