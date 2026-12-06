"""Redacted, scope-filtered audit projections for the Web audit workspace."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AuditEventProjection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    audit_id: UUID
    action: str
    object_type: str
    object_id: str
    data_classification: str
    event_version: int = Field(ge=1)
    created_at: datetime


class AuditEventListResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    events: tuple[AuditEventProjection, ...]
