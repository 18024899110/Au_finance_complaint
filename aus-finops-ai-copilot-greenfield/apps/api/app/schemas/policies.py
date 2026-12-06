"""Strict API commands and metadata-only responses for tenant policy intake."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.policy_types import PolicyApplicability, PolicyVersionRef


class TenantPolicyUploadRequest(BaseModel):
    """Untrusted upload metadata; the stream is admitted separately by Plan 03 safety services."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    client_request_id: UUID
    title: str = Field(min_length=1, max_length=256)
    applicability: PolicyApplicability
    original_filename: str = Field(min_length=1, max_length=255)
    declared_content_type: str = Field(min_length=1, max_length=128)
    declared_size_bytes: int = Field(ge=1)


class TenantPolicyUploadResponse(BaseModel):
    """Policy lifecycle reference without document content or object-storage identifiers."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy: PolicyVersionRef


class PolicyReviewRequest(BaseModel):
    """Human decision over one exact safely processed policy source version."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=1, max_length=2_000)
    expected_version: int = Field(ge=1)


class TenantPolicyMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: UUID
    title: str
    product_area: str
    jurisdiction: str
    lifecycle_status: str
    current_policy_version_id: UUID | None
    pending_policy_version_id: UUID | None
    version: int = Field(ge=1)


class TenantPolicyMetadataList(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    policies: tuple[TenantPolicyMetadata, ...]
