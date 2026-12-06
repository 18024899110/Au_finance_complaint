"""Metadata-only API contracts for tenant historical-experience enablement."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.experience import TenantExperienceFeatureConfigRef


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExperienceFeatureEnableRequest(_StrictModel):
    config: TenantExperienceFeatureConfigRef
    evaluation_report_id: UUID
    evaluation_report_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    operation_id: UUID


class ExperienceFeatureApprovalRequest(_StrictModel):
    expected_proposal_version: int = Field(ge=1)
    evaluation_report_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    operation_id: UUID


class ExperienceFeatureKillSwitchRequest(_StrictModel):
    reason_code: str = Field(min_length=1, max_length=128)
    operation_id: UUID | None = None
    evaluation_report_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class ExperienceFeatureMetadata(_StrictModel):
    proposal_id: UUID
    config: TenantExperienceFeatureConfigRef
    status: str
    version: int = Field(ge=1)
    evaluation_report_id: UUID | None = None

