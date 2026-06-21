"""
LangGraph workflow state schema.

ComplaintWorkflowState is the typed state object threaded through
every node of the LangGraph complaint analysis graph.

Design principles:
- All fields are Optional at init; nodes populate them progressively
- Sensitive fields (complaint_text) are replaced by redacted_text before AI steps
- execution_metadata captures observability data (node timings, tool calls)
- This schema is the single source of truth shared by agent and API
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field


class EvidenceChunk(BaseModel):
    chunk_id: str
    document_id: str
    document_title: str
    document_type: str
    section: Optional[str] = None
    content: str
    relevance_score: float
    rerank_score: Optional[float] = None
    source_metadata: dict = Field(default_factory=dict)


class Citation(BaseModel):
    citation_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    claim_text: str
    chunk_id: str
    support_type: str  # direct | inferred | partial | unsupported
    verified: bool = False


class RiskFlag(BaseModel):
    flag_type: str
    description: str
    severity: str  # low | medium | high | critical


class CaseClassification(BaseModel):
    category: str
    product_area: str
    confidence: float
    risk_score: float
    requires_review: bool
    risk_flags: list[RiskFlag] = Field(default_factory=list)


class WorkflowExecutionMetadata(BaseModel):
    run_id: str
    started_at: Optional[str] = None
    node_timings: dict[str, float] = Field(default_factory=dict)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    langsmith_run_id: Optional[str] = None


class ComplaintWorkflowState(BaseModel):
    """
    Typed state for the LangGraph complaint analysis workflow.
    Implements all fields referenced in the blueprint Section 11.1.
    """
    # ── Identity ──────────────────────────────────────────────────────────
    case_id: str
    tenant_id: str
    user_id: str

    # ── Input ─────────────────────────────────────────────────────────────
    complaint_text: str
    complaint_channel: Optional[str] = None
    product_area: Optional[str] = None
    case_metadata: dict = Field(default_factory=dict)

    # ── After redaction ────────────────────────────────────────────────────
    redacted_text: Optional[str] = None
    pii_fields_detected: list[str] = Field(default_factory=list)

    # ── After classification ───────────────────────────────────────────────
    case_summary: Optional[str] = None
    case_classification: Optional[CaseClassification] = None

    # ── After retrieval ────────────────────────────────────────────────────
    retrieval_plan: Optional[dict] = None
    retrieved_evidence: list[EvidenceChunk] = Field(default_factory=list)
    reranked_evidence: list[EvidenceChunk] = Field(default_factory=list)

    # ── After analysis ─────────────────────────────────────────────────────
    analysis_findings: Optional[dict] = None

    # ── After draft ───────────────────────────────────────────────────────
    draft_response: Optional[str] = None
    draft_structured: Optional[dict] = None

    # ── After citation verification ────────────────────────────────────────
    citations: list[Citation] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)

    # ── After risk check ───────────────────────────────────────────────────
    risk_flags: list[RiskFlag] = Field(default_factory=list)
    review_required: bool = False
    escalation_reason: Optional[str] = None

    # ── Final ────────────────────────────────────────────────────────────
    final_status: Optional[str] = None  # draft_ready | review_required | escalated | error

    # ── Observability ────────────────────────────────────────────────────
    execution_metadata: WorkflowExecutionMetadata = Field(
        default_factory=lambda: WorkflowExecutionMetadata(run_id=str(uuid.uuid4()))
    )
