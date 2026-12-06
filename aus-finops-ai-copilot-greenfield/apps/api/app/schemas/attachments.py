"""Safe attachment API projections without object storage references."""
from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict


class AttachmentProjection(BaseModel):
    model_config = ConfigDict(frozen=True)

    attachment_id: UUID
    source_id: UUID
    current_source_version_id: UUID | None
    pending_source_version_id: UUID | None
    processing_status: str
    lifecycle_status: str
    authoritative_bytes: int | None
    authoritative_page_count: int | None
    extraction_quality: str | None
    failure_code: str | None
    warning_codes: tuple[str, ...]
    version: int


class AttachmentListResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    attachments: tuple[AttachmentProjection, ...]


class AttachmentUploadResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    attachment_id: UUID
    source_id: UUID
    source_version_id: UUID
    processing_job_id: UUID
    status: str = "uploaded"
    was_duplicate: bool


class AttachmentReprocessResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_version_id: UUID
    processing_job_id: UUID
    status: str = "uploaded"
