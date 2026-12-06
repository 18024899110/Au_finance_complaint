"""Strict HTTP contracts for safe human-review task projections."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.compliance import (
    DraftReviewResolution,
    DraftReviewTaskStatus,
    DraftReviewTaskType,
)


class _Plan06Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReviewTaskView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: UUID
    case_id: UUID
    draft_version_id: UUID
    task_type: DraftReviewTaskType
    status: DraftReviewTaskStatus
    state_version: int = Field(ge=1)
    assigned_to: UUID | None
    created_at: datetime
    updated_at: datetime


class ReviewTaskListResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tasks: tuple[ReviewTaskView, ...]


class ClaimReviewTaskRequest(_Plan06Request):
    expected_task_version: int = Field(ge=1)


class ResolveReviewTaskRequest(_Plan06Request):
    resolution: DraftReviewResolution
    reason: str = Field(min_length=1, max_length=4096)
    support_artifact_id: UUID | None = None
    expected_task_version: int = Field(ge=1)
    client_request_id: UUID


class ResolvedReviewTaskResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: UUID
