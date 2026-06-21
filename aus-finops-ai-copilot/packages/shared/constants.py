"""
Shared constants for AUS FinOps AI Copilot.
Imported by API, worker, and agent layers.
"""

# ── Roles ─────────────────────────────────────────────────────────────────────
ROLE_OPERATOR        = "operator"
ROLE_REVIEWER        = "reviewer"
ROLE_ADMIN           = "admin"
ROLE_COMPLIANCE_LEAD = "compliance_lead"

REVIEWER_ROLES = {ROLE_REVIEWER, ROLE_ADMIN, ROLE_COMPLIANCE_LEAD}

# ── Case statuses ─────────────────────────────────────────────────────────────
CASE_STATUS_OPEN             = "open"
CASE_STATUS_IN_TRIAGE        = "in_triage"
CASE_STATUS_AWAITING_REVIEW  = "awaiting_review"
CASE_STATUS_UNDER_REVIEW     = "under_review"
CASE_STATUS_ESCALATED        = "escalated"
CASE_STATUS_RESOLVED         = "resolved"
CASE_STATUS_CLOSED           = "closed"

# ── Risk flag types ───────────────────────────────────────────────────────────
RISK_HARDSHIP              = "hardship"
RISK_VULNERABLE_CUSTOMER   = "vulnerable_customer"
RISK_FRAUD_INDICATOR       = "fraud_indicator"
RISK_LEGAL_THREAT          = "legal_threat"
RISK_REGULATOR_ESCALATION  = "regulator_escalation_risk"
RISK_POLICY_CONFLICT       = "policy_conflict"
RISK_INSUFFICIENT_EVIDENCE = "insufficient_evidence"

# Flags that always trigger human review
AUTO_REVIEW_FLAGS = {
    RISK_HARDSHIP,
    RISK_VULNERABLE_CUSTOMER,
    RISK_FRAUD_INDICATOR,
    RISK_LEGAL_THREAT,
    RISK_REGULATOR_ESCALATION,
}

# ── SLA targets (business days) ───────────────────────────────────────────────
SLA_CRITICAL_DAYS = 1
SLA_HIGH_DAYS     = 3
SLA_MEDIUM_DAYS   = 5
SLA_LOW_DAYS      = 10

# ── Document types ────────────────────────────────────────────────────────────
DOC_TYPE_POLICY          = "policy"
DOC_TYPE_PRODUCT_TERMS   = "product_terms"
DOC_TYPE_HISTORICAL_CASE = "historical_case"
DOC_TYPE_TEMPLATE        = "template"
DOC_TYPE_MANUAL          = "manual"

# ── Audit event types ─────────────────────────────────────────────────────────
AUDIT_CASE_CREATED      = "case.created"
AUDIT_CASE_UPDATED      = "case.updated"
AUDIT_WORKFLOW_STARTED  = "workflow.started"
AUDIT_WORKFLOW_COMPLETE = "workflow.completed"
AUDIT_REVIEW_SUBMITTED  = "review.submitted"
AUDIT_CASE_ESCALATED    = "case.escalated"
AUDIT_CASE_RESOLVED     = "case.resolved"
AUDIT_DOCUMENT_UPLOADED = "document.uploaded"
AUDIT_DOCUMENT_INDEXED  = "document.indexed"
