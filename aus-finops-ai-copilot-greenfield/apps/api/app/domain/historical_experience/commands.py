"""Command inputs for the HistoricalCaseExperienceService façade."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.experience import ExperienceApprovalStage, ExperienceLifecycleStatus


class ExperienceCommand(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant_id: UUID
    actor_id: UUID
    expected_version: int = Field(ge=1)


class ReviewExperienceCommand(ExperienceCommand):
    version_id: UUID
    stage: ExperienceApprovalStage
    decision: str = Field(pattern=r"^(approve|reject)$")
    reason: str = Field(min_length=1, max_length=2000)


class TransitionExperienceCommand(ExperienceCommand):
    version_id: UUID
    target: ExperienceLifecycleStatus
    reason_code: str = Field(min_length=1, max_length=128)
