"""Strict metadata-only commands for official source allowlist governance."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.policy_types import OfficialSourceStatus


class OfficialSourceProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    client_request_id: UUID
    authority: str = Field(min_length=1, max_length=256)
    jurisdiction: str = Field(min_length=1, max_length=64)
    https_origin: str = Field(min_length=1, max_length=512)
    path_prefixes: tuple[str, ...] = Field(min_length=1)
    entrypoint_url: str = Field(min_length=1, max_length=2_048)
    expected_content_types: tuple[str, ...] = Field(min_length=1)
    sync_schedule_ref: str = Field(min_length=1, max_length=256)


class OfficialSourceDecisionRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=1, max_length=2_000)
    expected_version: int = Field(ge=1)


class OfficialSourceSuspensionRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2_000)


class OfficialSourceReenableRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    client_request_id: UUID
    expected_version: int = Field(ge=1)


class OfficialSourceMetadata(BaseModel):
    """Non-content response safe for System Administrator administration screens."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: UUID
    authority: str
    jurisdiction: str
    https_origin: str | None
    path_prefixes: tuple[str, ...]
    entrypoint_url: str | None
    status: OfficialSourceStatus
    current_config_version_id: UUID | None
    pending_config_version_id: UUID | None
    current_configuration_hash: str | None
    pending_configuration_hash: str | None
    version: int = Field(ge=1)
