"""Document schemas."""
import uuid
from datetime import datetime
from typing import Literal
from pydantic import BaseModel

IngestionStatus = Literal["pending", "processing", "indexed", "failed"]


class DocumentResponse(BaseModel):
    document_id: uuid.UUID
    tenant_id: uuid.UUID
    title: str
    document_type: str
    product_area: str
    sensitivity: str
    ingestion_status: IngestionStatus
    current_version_id: uuid.UUID | None
    chunk_count: int
    uploaded_by: uuid.UUID
    created_at: datetime
    updated_at: datetime
    model_config = {"from_attributes": True}


class DocumentListResponse(BaseModel):
    items: list[DocumentResponse]
    total: int
    page: int
    page_size: int
    pages: int


class DocumentVersionResponse(BaseModel):
    version_id: uuid.UUID
    document_id: uuid.UUID
    version_number: int
    storage_path: str
    checksum: str
    effective_date: datetime | None
    status: str
    created_at: datetime
    model_config = {"from_attributes": True}


class CaseAttachmentResponse(BaseModel):
    attachment_id: uuid.UUID
    case_id: uuid.UUID
    filename: str
    storage_path: str
    content_type: str
    description: str | None
    uploaded_by: uuid.UUID
    created_at: datetime
    model_config = {"from_attributes": True}
