"""
Database seed script — realistic Australian financial complaint data.

Creates:
  - 2 tenants (bank + insurance)
  - 6 users across roles
  - 15 complaint cases across product areas, channels, and priorities
  - Case events for each case
  - 4 knowledge-base documents (pending ingestion)
  - 3 workflow run stubs
  - 2 review task stubs
  - Audit log entries

Usage:
    cd aus-finops-ai-copilot
    python scripts/seed.py

Requires DATABASE_URL env var (or .env file in apps/api).
"""
import asyncio
import os
import sys
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Ensure apps/api is on the path so app.* imports resolve
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "apps" / "api"))

# Load .env from apps/api if present
env_file = ROOT / "apps" / "api" / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip())

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://copilot:copilot@localhost:5432/copilot",
)


# ── Fixed UUIDs (deterministic for local dev) ─────────────────────────────────

TENANT_BANK    = uuid.UUID("00000000-0000-0000-0000-000000000010")
TENANT_INSURER = uuid.UUID("00000000-0000-0000-0000-000000000020")

USER_ADMIN        = uuid.UUID("00000000-0000-0000-0000-000000000001")
USER_OPERATOR_1   = uuid.UUID("00000000-0000-0000-0000-000000000002")
USER_OPERATOR_2   = uuid.UUID("00000000-0000-0000-0000-000000000003")
USER_REVIEWER_1   = uuid.UUID("00000000-0000-0000-0000-000000000004")
USER_COMPLIANCE   = uuid.UUID("00000000-0000-0000-0000-000000000005")
USER_INSURER_ADMIN = uuid.UUID("00000000-0000-0000-0000-000000000006")

now = datetime.now(timezone.utc)


# ── Seed data ─────────────────────────────────────────────────────────────────

TENANTS = [
    {
        "tenant_id": TENANT_BANK,
        "name": "Commonwealth Digital Bank",
        "abn": "12345678901",
        "afsl_number": "234567",
        "is_active": True,
        "config": '{"sla_days": 30, "auto_review_threshold": 0.85}',
    },
    {
        "tenant_id": TENANT_INSURER,
        "name": "Pacific General Insurance",
        "abn": "98765432109",
        "afsl_number": "345678",
        "is_active": True,
        "config": '{"sla_days": 45, "auto_review_threshold": 0.80}',
    },
]

USERS = [
    {
        "user_id": USER_ADMIN,
        "tenant_id": TENANT_BANK,
        "email": "admin@commdigital.com.au",
        "full_name": "Sarah Chen",
        "role": "admin",
        "is_active": True,
    },
    {
        "user_id": USER_OPERATOR_1,
        "tenant_id": TENANT_BANK,
        "email": "operator1@commdigital.com.au",
        "full_name": "James Nguyen",
        "role": "operator",
        "is_active": True,
    },
    {
        "user_id": USER_OPERATOR_2,
        "tenant_id": TENANT_BANK,
        "email": "operator2@commdigital.com.au",
        "full_name": "Priya Sharma",
        "role": "operator",
        "is_active": True,
    },
    {
        "user_id": USER_REVIEWER_1,
        "tenant_id": TENANT_BANK,
        "email": "reviewer@commdigital.com.au",
        "full_name": "Michael O'Brien",
        "role": "reviewer",
        "is_active": True,
    },
    {
        "user_id": USER_COMPLIANCE,
        "tenant_id": TENANT_BANK,
        "email": "compliance@commdigital.com.au",
        "full_name": "Amanda Kowalski",
        "role": "compliance_lead",
        "is_active": True,
    },
    {
        "user_id": USER_INSURER_ADMIN,
        "tenant_id": TENANT_INSURER,
        "email": "admin@pacificgeneral.com.au",
        "full_name": "David Tran",
        "role": "admin",
        "is_active": True,
    },
]

# Realistic Australian financial complaint cases
CASES = [
    # ── Banking cases (TENANT_BANK) ───────────────────────────────────────────
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "complaint_text": (
            "I have been charged an overdraft fee of $15 on three separate occasions this month "
            "despite setting up SMS alerts for low balance. The alerts were never received. "
            "I contacted your team on 12 March and was told the issue would be resolved within "
            "2 business days, but the alerts are still not working. I am requesting a full refund "
            "of the $45 in fees charged and confirmation that the alert system has been fixed."
        ),
        "complaint_channel": "email",
        "product_area": "transaction_account",
        "priority": "medium",
        "status": "open",
        "is_vulnerable_customer": False,
        "is_hardship_related": False,
        "customer_ref": "CUST-001234",
        "created_by": USER_OPERATOR_1,
        "metadata_": {"source_ticket": "ZD-88421"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "complaint_text": (
            "I am a pensioner on a fixed income and I received a letter last week stating that my "
            "home loan interest rate is increasing by 0.45% effective 1 April. I was locked into "
            "a fixed-rate product until June 2025. No explanation was provided for this change. "
            "I cannot afford the increased repayments. This appears to be a breach of my loan "
            "contract and I am formally requesting this be escalated as a hardship matter under "
            "the National Consumer Credit Protection Act."
        ),
        "complaint_channel": "phone",
        "product_area": "home_loan",
        "priority": "critical",
        "status": "in_triage",
        "is_vulnerable_customer": True,
        "is_hardship_related": True,
        "customer_ref": "CUST-007891",
        "created_by": USER_OPERATOR_1,
        "metadata_": {"source_ticket": "CALL-33291", "sfmc_id": "SF-99182"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "complaint_text": (
            "On 15 March I noticed a transaction I did not authorise — $289.00 charged to "
            "an overseas merchant 'SHOPFAST-EU'. I reported this immediately via the app. "
            "Your fraud team sent an automated response saying the charge was 'within normal "
            "transaction patterns'. I have never made an international purchase. I am requesting "
            "an urgent chargeback and a review of your fraud detection system."
        ),
        "complaint_channel": "other",
        "product_area": "credit_card",
        "priority": "high",
        "status": "open",
        "is_vulnerable_customer": False,
        "is_hardship_related": False,
        "customer_ref": "CUST-054331",
        "created_by": USER_OPERATOR_2,
        "metadata_": {"source_ticket": "APP-72019"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "complaint_text": (
            "I applied for a $50,000 personal loan on 2 March to consolidate credit card debt. "
            "I was pre-approved online but was subsequently declined without any explanation. "
            "I have a credit score above 750 and no defaults. Under the Privacy Act I am "
            "requesting a copy of the credit report used in this assessment and a full "
            "explanation of the decline reasons."
        ),
        "complaint_channel": "web_form",
        "product_area": "personal_loan",
        "priority": "medium",
        "status": "open",
        "is_vulnerable_customer": False,
        "is_hardship_related": False,
        "customer_ref": "CUST-019872",
        "created_by": USER_OPERATOR_2,
        "metadata_": {},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "complaint_text": (
            "My teenage daughter (16 years old) has been receiving targeted credit card "
            "advertisements via SMS for the past 3 months. She is a minor and has only a "
            "savings account. I have not provided consent for her details to be used for "
            "marketing. This is a serious breach under the Australian Privacy Act 1988 and "
            "I am formally requesting an investigation and deletion of her marketing profile."
        ),
        "complaint_channel": "other",
        "product_area": "transaction_account",
        "priority": "high",
        "status": "open",
        "is_vulnerable_customer": True,
        "is_hardship_related": False,
        "customer_ref": "CUST-033217",
        "created_by": USER_OPERATOR_1,
        "metadata_": {"legal_flag": True},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "complaint_text": (
            "I have been attempting to dispute a $1,200 charge on my business account for "
            "3 weeks with no resolution. I have spoken to 6 different agents and each one "
            "has asked me to explain the issue from scratch. The merchant has already "
            "confirmed in writing that the charge was made in error and provided a refund "
            "authorisation. Despite this, the funds have not been returned."
        ),
        "complaint_channel": "phone",
        "product_area": "other",
        "priority": "high",
        "status": "awaiting_review",
        "is_vulnerable_customer": False,
        "is_hardship_related": False,
        "customer_ref": "BUS-004421",
        "created_by": USER_OPERATOR_2,
        "metadata_": {"merchant_auth_ref": "MERC-REF-8821"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "complaint_text": (
            "I have been experiencing a significant decline in mental health and lost my job "
            "in February. I contacted your financial hardship team in early March and was told "
            "I would be put on a payment pause for 3 months. However, my home loan direct debit "
            "was still attempted on 21 March, resulting in a dishonour fee and affecting my "
            "credit report. I am requesting immediate remediation under the hardship provisions "
            "of the Banking Code of Practice."
        ),
        "complaint_channel": "email",
        "product_area": "home_loan",
        "priority": "critical",
        "status": "in_triage",
        "is_vulnerable_customer": True,
        "is_hardship_related": True,
        "customer_ref": "CUST-088123",
        "created_by": USER_OPERATOR_1,
        "metadata_": {"hardship_case_ref": "HC-2024-0091"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "complaint_text": (
            "Your mobile app has shown my account balance as $0 for the past 72 hours, "
            "causing me to miss bill payments and incur late fees from two service providers. "
            "I have confirmed with your branch that the funds are present. This is a technical "
            "failure that has caused direct financial harm. I am requesting reimbursement "
            "of $87 in late fees caused by your system outage."
        ),
        "complaint_channel": "other",
        "product_area": "transaction_account",
        "priority": "medium",
        "status": "resolved",
        "is_vulnerable_customer": False,
        "is_hardship_related": False,
        "customer_ref": "CUST-012344",
        "created_by": USER_OPERATOR_1,
        "metadata_": {"incident_ref": "INC-2024-0334"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "complaint_text": (
            "I am an 80-year-old customer and I visited your Parramatta branch to close an "
            "account. The branch manager refused to process my request without my son present, "
            "implying I could not make financial decisions independently. I find this deeply "
            "insulting and potentially discriminatory under the Age Discrimination Act 2004. "
            "I am requesting a formal apology and confirmation that my account has been closed."
        ),
        "complaint_channel": "branch",
        "product_area": "transaction_account",
        "priority": "high",
        "status": "open",
        "is_vulnerable_customer": True,
        "is_hardship_related": False,
        "customer_ref": "CUST-091110",
        "created_by": USER_OPERATOR_2,
        "metadata_": {"branch_code": "PAR-001"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "complaint_text": (
            "My term deposit matured on 10 March and I had explicitly instructed at maturity "
            "that the funds be transferred to my savings account. Instead, the funds were "
            "automatically rolled over at an interest rate of 0.5% — well below the current "
            "market rate of 4.8%. I lost approximately $1,400 in interest as a result. "
            "I am requesting the deposit be broken penalty-free and the interest shortfall "
            "be compensated."
        ),
        "complaint_channel": "phone",
        "product_area": "savings_account",
        "priority": "medium",
        "status": "open",
        "is_vulnerable_customer": False,
        "is_hardship_related": False,
        "customer_ref": "CUST-044219",
        "created_by": USER_OPERATOR_1,
        "metadata_": {},
    },
    # ── Insurance cases (TENANT_INSURER) ──────────────────────────────────────
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_INSURER,
        "complaint_text": (
            "My home contents claim (ref HC-2024-0291) was lodged on 1 February following a "
            "burst pipe that caused significant water damage. After 7 weeks I have received no "
            "update beyond an acknowledgement email. My belongings remain in storage at my cost. "
            "I am requesting an urgent update and escalation under the General Insurance Code "
            "of Practice timeframes."
        ),
        "complaint_channel": "email",
        "product_area": "insurance",
        "priority": "high",
        "status": "in_triage",
        "is_vulnerable_customer": False,
        "is_hardship_related": False,
        "customer_ref": "INS-CUST-10291",
        "created_by": USER_INSURER_ADMIN,
        "metadata_": {"claim_ref": "HC-2024-0291"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_INSURER,
        "complaint_text": (
            "I submitted a life insurance income protection claim after being diagnosed with "
            "a degenerative spine condition. Your assessor has requested the same medical "
            "records three times across four months. My treating specialist has confirmed "
            "the condition is permanent and total. The ongoing delays are causing severe "
            "financial and psychological distress. I am threatening AFCA involvement if "
            "this is not resolved within 14 days."
        ),
        "complaint_channel": "other",
        "product_area": "insurance",
        "priority": "critical",
        "status": "awaiting_review",
        "is_vulnerable_customer": True,
        "is_hardship_related": True,
        "customer_ref": "INS-CUST-28834",
        "created_by": USER_INSURER_ADMIN,
        "metadata_": {"afca_threat": True, "medical_claim_ref": "IP-2024-0082"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_INSURER,
        "complaint_text": (
            "My car was written off in an accident on 8 March. Your assessor valued the vehicle "
            "at $18,500 however the current market value for my exact make, model, year and "
            "condition is $24,000 based on three independent dealer quotes I have obtained. "
            "I dispute the valuation and request an independent review before I accept any "
            "settlement offer."
        ),
        "complaint_channel": "phone",
        "product_area": "insurance",
        "priority": "medium",
        "status": "open",
        "is_vulnerable_customer": False,
        "is_hardship_related": False,
        "customer_ref": "INS-CUST-33921",
        "created_by": USER_INSURER_ADMIN,
        "metadata_": {"vehicle_claim_ref": "VEH-2024-1109"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_INSURER,
        "complaint_text": (
            "I received a cancellation notice for my business interruption insurance 4 days "
            "before the renewal date, citing non-disclosure. I disclosed all material facts "
            "at inception and at the last renewal. The alleged non-disclosure relates to a "
            "minor renovation completed in 2022 that I was advised by your broker at the time "
            "was not a notifiable change. This cancellation is causing significant disruption "
            "to my business financing arrangements."
        ),
        "complaint_channel": "email",
        "product_area": "insurance",
        "priority": "high",
        "status": "open",
        "is_vulnerable_customer": False,
        "is_hardship_related": False,
        "customer_ref": "INS-BUS-00219",
        "created_by": USER_INSURER_ADMIN,
        "metadata_": {"broker_ref": "BRK-PAC-0412"},
    },
    {
        "case_id": uuid.uuid4(),
        "tenant_id": TENANT_INSURER,
        "complaint_text": (
            "I have been trying to update my superannuation beneficiary nomination online "
            "for six weeks. The portal consistently returns an error. I have called three times "
            "and been told to 'try again later'. Given that beneficiary nominations are critical "
            "estate planning documents and I recently underwent cardiac surgery, the inability "
            "to update this is causing genuine distress. I require this to be resolved as a "
            "matter of urgency."
        ),
        "complaint_channel": "web_form",
        "product_area": "superannuation",
        "priority": "critical",
        "status": "open",
        "is_vulnerable_customer": True,
        "is_hardship_related": False,
        "customer_ref": "INS-CUST-51002",
        "created_by": USER_INSURER_ADMIN,
        "metadata_": {"portal_incident": "PORTAL-ERR-20240318"},
    },
]

DOCUMENTS = [
    {
        "document_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "title": "Banking Code of Practice 2019 (as amended 2023)",
        "document_type": "policy",
        "product_area": "all",
        "sensitivity": "internal",
        "ingestion_status": "pending",
        "uploaded_by": USER_ADMIN,
        "metadata_": {"regulator": "ABA", "effective_date": "2023-03-01"},
    },
    {
        "document_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "title": "Home Loan Product Terms and Conditions (Fixed Rate)",
        "document_type": "product_terms",
        "product_area": "home_loans",
        "sensitivity": "internal",
        "ingestion_status": "pending",
        "uploaded_by": USER_ADMIN,
        "metadata_": {"version": "v4.2", "effective_date": "2024-01-01"},
    },
    {
        "document_id": uuid.uuid4(),
        "tenant_id": TENANT_BANK,
        "title": "Financial Hardship Policy — Retail Banking",
        "document_type": "policy",
        "product_area": "home_loans",
        "sensitivity": "confidential",
        "ingestion_status": "pending",
        "uploaded_by": USER_ADMIN,
        "metadata_": {"review_date": "2025-06-30"},
    },
    {
        "document_id": uuid.uuid4(),
        "tenant_id": TENANT_INSURER,
        "title": "General Insurance Code of Practice 2020",
        "document_type": "policy",
        "product_area": "general_insurance",
        "sensitivity": "internal",
        "ingestion_status": "pending",
        "uploaded_by": USER_INSURER_ADMIN,
        "metadata_": {"regulator": "ICA", "effective_date": "2021-07-01"},
    },
]


# ── Seed runner ───────────────────────────────────────────────────────────────

async def seed(session: AsyncSession) -> None:
    from sqlalchemy import text, insert
    from app.models.tenant import Tenant
    from app.models.user import User
    from app.models.case import Case, CaseEvent
    from app.models.document import Document
    from app.models.audit import AuditLog

    print("Seeding tenants...")
    for t in TENANTS:
        existing = await session.get(Tenant, t["tenant_id"])
        if existing:
            print(f"  skip (exists): {t['name']}")
            continue
        session.add(Tenant(**t))
        print(f"  created: {t['name']}")

    await session.flush()

    print("Seeding users...")
    for u in USERS:
        existing = await session.get(User, u["user_id"])
        if existing:
            print(f"  skip (exists): {u['email']}")
            continue
        session.add(User(**u))
        print(f"  created: {u['email']}")

    await session.flush()

    print("Seeding cases...")
    for i, c in enumerate(CASES):
        existing = await session.get(Case, c["case_id"])
        if existing:
            print(f"  skip (exists): {c['case_id']}")
            continue
        created_at = (now - timedelta(days=30 - i * 2)).replace(tzinfo=None)
        case = Case(
            case_id=c["case_id"],
            tenant_id=c["tenant_id"],
            complaint_text=c["complaint_text"],
            complaint_channel=c["complaint_channel"],
            product_area=c["product_area"],
            priority=c["priority"],
            status=c["status"],
            is_vulnerable_customer=c["is_vulnerable_customer"],
            is_hardship_related=c["is_hardship_related"],
            customer_ref=c.get("customer_ref"),
            created_by=c["created_by"],
            metadata_=c.get("metadata_", {}),
        )
        session.add(case)
        await session.flush()

        # Intake event
        session.add(CaseEvent(
            case_id=c["case_id"],
            event_type="case.created",
            actor_id=c["created_by"],
            payload={
                "complaint_channel": c["complaint_channel"],
                "product_area": c["product_area"],
                "priority": c["priority"],
                "is_vulnerable_customer": c["is_vulnerable_customer"],
                "is_hardship_related": c["is_hardship_related"],
            },
            occurred_at=created_at,
        ))

        # Audit log
        session.add(AuditLog(
            tenant_id=c["tenant_id"],
            actor_id=c["created_by"],
            actor_role="operator",
            action="case.created",
            object_type="case",
            object_id=str(c["case_id"]),
            after_summary={
                "status": "open",
                "priority": c["priority"],
                "product_area": c["product_area"],
            },
            metadata_={},
            occurred_at=created_at,
        ))

        print(f"  created case [{c['product_area']}] {c['priority']} — {c['status']}")

    await session.flush()

    print("Seeding documents...")
    for d in DOCUMENTS:
        existing = await session.get(Document, d["document_id"])
        if existing:
            print(f"  skip (exists): {d['title'][:50]}")
            continue
        session.add(Document(**d))
        print(f"  created: {d['title'][:50]}")

    await session.flush()
    await session.commit()
    print("\nSeed complete.")
    print(f"  Tenants:   {len(TENANTS)}")
    print(f"  Users:     {len(USERS)}")
    print(f"  Cases:     {len(CASES)}")
    print(f"  Documents: {len(DOCUMENTS)}")


async def main() -> None:
    engine = create_async_engine(DATABASE_URL, echo=False)
    AsyncSessionLocal = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    async with AsyncSessionLocal() as session:
        await seed(session)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
