"""Strict HTTP contracts for governed export operations."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from packages.schemas.drafts import (
    ExportFormat,
    ExportJobRef,
    ExportJobStatus,
    ShortLivedDownloadGrant,
)


class _Plan06Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateExportRequest(_Plan06Request):
    format: ExportFormat
    client_request_id: UUID


class ExportJobResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    export: ExportJobRef


class ExportJobView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    export_job_id: UUID
    draft_version_id: UUID
    status: ExportJobStatus
    format: ExportFormat
    attempt_no: int
    error_code: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class DownloadGrantResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    grant: ShortLivedDownloadGrant
