"""Reference-only results for the Draft human-review workflow."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.compliance import DraftReviewTaskStatus, DraftReviewTaskType


class DraftReviewTaskRef(BaseModel):
    """Safe task identity carried in runtime state and API projections."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: UUID
    draft_version_id: UUID
    evaluation_id: UUID
    finding_id: UUID
    task_type: DraftReviewTaskType
    status: DraftReviewTaskStatus
    state_version: int = Field(ge=1)


class ReviewResolutionResult(BaseModel):
    """Reference-only result of a reviewer action."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task: DraftReviewTaskRef
    disposition_id: UUID
    resumed_run_id: UUID | None = None
