"""Safe Case list projections for the role-aware Web workspace."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CaseProjection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: UUID
    technical_state: str
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class CaseListResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    cases: tuple[CaseProjection, ...]
