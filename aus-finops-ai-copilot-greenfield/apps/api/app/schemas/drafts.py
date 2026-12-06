"""Strict HTTP contracts for immutable Draft operations."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.drafts import DraftView, ManualSectionInput


class _Plan06Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ManualDraftEditRequest(_Plan06Request):
    base_content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    client_request_id: UUID
    sections: tuple[ManualSectionInput, ...] = Field(min_length=1)


class DraftListResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    drafts: tuple[DraftView, ...]


class DraftSubmissionRequest(_Plan06Request):
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    compliance_evaluation_id: UUID
    reason: str = Field(min_length=1, max_length=4096)
    client_request_id: UUID


class DraftApprovalDecisionRequest(_Plan06Request):
    decision: str = Field(pattern=r"^(approve|reject|request_revision)$")
    reason: str = Field(min_length=1, max_length=4096)
    client_request_id: UUID
