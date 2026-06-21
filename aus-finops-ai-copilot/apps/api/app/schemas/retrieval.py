"""Retrieval and citation schemas."""
import uuid
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class RetrievalRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=2000)
    document_types: list[str] | None = None
    product_area: str | None = None
    top_k: int = Field(10, ge=1, le=50)
    case_id: uuid.UUID | None = None


class EvidenceChunk(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    document_type: str
    section: str | None
    content: str
    relevance_score: float
    rerank_score: float | None
    source_metadata: dict


class RetrievalResponse(BaseModel):
    query: str
    chunks: list[EvidenceChunk]
    retrieval_log_id: uuid.UUID
    latency_ms: int


class CitationResponse(BaseModel):
    citation_id: uuid.UUID
    case_id: uuid.UUID
    draft_id: uuid.UUID
    chunk_id: uuid.UUID
    claim_text: str
    source_document_title: str
    source_section: str | None
    support_type: Literal["direct", "inferred", "partial", "unsupported"]
    verified: bool
    created_at: datetime
    model_config = {"from_attributes": True}
