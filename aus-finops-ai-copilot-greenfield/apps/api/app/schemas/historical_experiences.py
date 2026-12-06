"""Narrow, audited projections for governed historical experience APIs."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UsedExperienceReference(_StrictModel):
    version_id: UUID
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    rank: int = Field(ge=1)
    relevance_band: str
    adopted: bool
    affected_draft: bool
    sanitized_text: str = Field(min_length=1)


class UsedExperienceReferencesResponse(_StrictModel):
    run_id: UUID
    references: tuple[UsedExperienceReference, ...]


class LegacyHistoricalCaseRetirement(_StrictModel):
    code: str = "legacy_historical_case_retired"
    migration_state: str = "legacy_reference/quarantined"
