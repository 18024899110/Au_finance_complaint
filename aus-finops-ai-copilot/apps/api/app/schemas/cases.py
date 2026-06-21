"""
Case schemas — Pydantic models for case API request/response.
"""
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


# ── Enumerations ──────────────────────────────────────────────────────────────

CaseStatus = Literal[
    "open",
    "in_triage",
    "awaiting_review",
    "under_review",
    "escalated",
    "resolved",
    "closed",
]

CasePriority = Literal["low", "medium", "high", "critical"]

ComplaintChannel = Literal[
    "email", "phone", "web_form", "branch", "social_media", "afca", "other"
]

ProductArea = Literal[
    "home_loan",
    "personal_loan",
    "credit_card",
    "transaction_account",
    "savings_account",
    "term_deposit",
    "superannuation",
    "insurance",
    "investment",
    "other",
]


# ── Request schemas ───────────────────────────────────────────────────────────

class CaseCreateRequest(BaseModel):
    complaint_text: str = Field(
        ...,
        min_length=10,
        max_length=50_000,
        description="Raw complaint text as submitted by the customer",
    )
    complaint_channel: ComplaintChannel
    product_area: ProductArea
    customer_ref: str | None = Field(
        None,
        description="Internal customer reference number (masked in traces)",
    )
    priority: CasePriority = "medium"
    is_vulnerable_customer: bool = False
    is_hardship_related: bool = False
    metadata: dict = Field(default_factory=dict)


class CaseUpdateRequest(BaseModel):
    priority: CasePriority | None = None
    product_area: ProductArea | None = None
    assigned_to: uuid.UUID | None = None
    is_vulnerable_customer: bool | None = None
    is_hardship_related: bool | None = None
    metadata: dict | None = None


# ── Response schemas ──────────────────────────────────────────────────────────

class RiskFlag(BaseModel):
    flag_type: str
    description: str
    severity: Literal["low", "medium", "high", "critical"]


class CaseClassification(BaseModel):
    category: str
    product_area: str
    confidence: float
    risk_score: float
    requires_review: bool
    risk_flags: list[RiskFlag]


class CaseResponse(BaseModel):
    case_id: uuid.UUID
    tenant_id: uuid.UUID
    complaint_text: str
    complaint_channel: str
    product_area: str
    status: str
    priority: str
    is_vulnerable_customer: bool
    is_hardship_related: bool
    customer_ref: str | None
    classification: CaseClassification | None
    created_at: datetime
    updated_at: datetime
    created_by: uuid.UUID
    assigned_to: uuid.UUID | None
    current_run_id: uuid.UUID | None
    metadata: dict

    model_config = {"from_attributes": True}


class CaseListResponse(BaseModel):
    items: list[CaseResponse]
    total: int
    page: int
    page_size: int
    pages: int


class CaseEventResponse(BaseModel):
    event_id: uuid.UUID
    case_id: uuid.UUID
    event_type: str
    actor_id: uuid.UUID | None
    payload: dict
    occurred_at: datetime

    model_config = {"from_attributes": True}


class CaseSummaryResponse(BaseModel):
    case_id: uuid.UUID
    run_id: uuid.UUID
    message: str = "Workflow queued successfully"
