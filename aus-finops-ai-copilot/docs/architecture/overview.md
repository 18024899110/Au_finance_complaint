# Architecture Overview — AUS FinOps AI Copilot

## System Purpose

An internal complaint operations platform for Australian financial institutions.
Helps staff handle customer complaints with AI-assisted triage, evidence retrieval,
grounded response drafting, citation verification, and human-review routing.

---

## Layer Architecture

### 1. Frontend (apps/web)

Next.js 15 + TypeScript + Tailwind CSS.

Pages:
- **Dashboard** — live metrics, recent cases, activity feed
- **Case List** — filtered, searchable case queue
- **Case Detail** — complaint text, AI classification, evidence panel, draft response, reviewer actions
- **Review Queue** — pending reviewer tasks sorted by SLA priority
- **Knowledge Base** — document library with ingestion status
- **Admin / Evaluation** — audit logs, LangSmith evaluation (Phase 8+)

The frontend is stateless — all data comes from the API. No business logic lives in the frontend.

---

### 2. API Layer (apps/api)

FastAPI (async) + Pydantic v2 + SQLAlchemy async.

Responsibilities:
- REST API for all frontend interactions
- Authentication boundary (JWT validation — Phase 9)
- Authorization and tenant scoping enforcement
- Business service orchestration
- Workflow triggering (enqueues Celery tasks)
- Citation validation (deterministic, NOT inside the agent)
- Audit event persistence

Routers:
- `/api/v1/cases` — complaint case CRUD and workflow trigger
- `/api/v1/documents` — knowledge base document management
- `/api/v1/retrieval` — evidence search and citation lookup
- `/api/v1/workflow` — run status and step inspection
- `/api/v1/reviews` — reviewer actions (approve/reject/escalate)
- `/api/v1/admin` — audit logs, system admin

Service layer (one service per domain):
- `case_service` — case lifecycle
- `document_service` — document management
- `retrieval_service` — hybrid search with reranking
- `workflow_service` — run persistence and status
- `review_service` — review task management
- `audit_service` — immutable audit log writes
- `evaluation_service` — offline evaluation (Phase 10)

---

### 3. Background Worker (apps/worker)

Celery 5 + Redis broker.

Queues:
- `ingestion` — document parsing, chunking, embedding, pgvector indexing
- `workflow` — LangGraph complaint analysis execution
- `evaluation` — offline evaluation jobs (Phase 10)

The worker is stateless. All shared state lives in PostgreSQL and Redis.
Tasks are idempotent — re-running on already-processed documents is safe.

---

### 4. Data Layer

#### PostgreSQL 16 + pgvector
Core relational data store. Tables (Phase 2):
- `tenants`, `users`, `roles` — multi-tenant RBAC
- `cases`, `case_events` — complaint case lifecycle
- `documents`, `document_versions` — knowledge base
- `chunks` — document chunks with vector embeddings (pgvector)
- `retrieval_logs` — every search logged for audit and evaluation
- `workflow_runs`, `workflow_steps` — LangGraph run persistence
- `citations` — evidence-to-claim mappings
- `review_tasks` — human review queue
- `audit_logs` — immutable append-only event log

#### Redis 7
- Celery task broker and result backend
- Session cache (Phase 9)

#### S3 / MinIO (local)
- Raw document files (versioned)
- Case evidence attachments
- Presigned URL delivery (never expose storage credentials to client)

---

### 5. AI / Agent Layer

#### LangGraph — workflow backbone
Stateful, interruptible graph with typed state (`ComplaintWorkflowState`).

Nodes:
1. `ingest_case` — load case, initialize state
2. `redact_sensitive_data` — PII scan and masking before AI steps
3. `classify_case` — structured classification with risk scoring
4. `plan_evidence_retrieval` — agent decides what to retrieve
5. `retrieve_policy_docs` — vector + keyword search, policy corpus
6. `retrieve_case_precedents` — historical case retrieval
7. `rerank_evidence` — rerank merged evidence pool
8. `analyze_case` — agent synthesizes findings
9. `draft_response` — grounded draft with citation references
10. `verify_citations` — deterministic check: every claim has evidence
11. `run_risk_guardrails` — deterministic risk flag evaluation
12. `route_review` — conditional routing: auto-finalize vs human review
13. `finalize_case` — persist results, update case status, write audit

#### LangChain — tools and model integration
Tools exposed to the agent:
- `search_policy_documents` — policy corpus search
- `search_product_terms` — product terms search
- `search_historical_cases` — precedent search
- `get_case_metadata` — structured case facts
- `validate_citations` — citation support check
- `risk_score_case` — deterministic risk scoring

#### LangSmith — observability and evaluation
- Per-run workflow traces
- Tool call visibility
- Evaluation dataset experiments
- Model/retrieval A/B comparison

---

## Security Boundaries

```
┌─────────────────────────────────────────────────────────┐
│  DETERMINISTIC BACKEND (API + services)                  │
│  - Authentication / JWT validation                       │
│  - Authorization (RBAC)                                 │
│  - Tenant row-level scoping                             │
│  - Final citation hard validation                        │
│  - Audit log persistence                                 │
│  - Release-to-customer permission gate                  │
│  - Document sensitivity enforcement                      │
└──────────────────────┬──────────────────────────────────┘
                       │ controlled interface
┌──────────────────────▼──────────────────────────────────┐
│  AGENT SCOPE (LangGraph nodes)                           │
│  - Decide what information is needed                     │
│  - Call retrieval tools                                  │
│  - Assess evidence sufficiency                           │
│  - Identify policy ambiguity                             │
│  - Suggest escalation                                    │
│  - Draft grounded response                               │
└─────────────────────────────────────────────────────────┘
```

This boundary is intentional. In a regulated financial environment, the agent's outputs are always subject to deterministic verification and human review gates.

---

## Data Flow: Complaint Case Analysis

```
Operator creates case (API)
        │
        ▼
Case persisted to DB
        │
        ▼
Operator triggers workflow (API /cases/{id}/run-workflow)
        │
        ▼
Celery task queued → Worker executes LangGraph graph
        │
        ├── redact PII
        ├── classify (LLM + structured output)
        ├── plan retrieval (agent)
        ├── hybrid search + rerank (pgvector + BM25)
        ├── analyze case (agent)
        ├── draft response (agent + citations)
        ├── verify citations (deterministic)
        ├── check risk flags (deterministic)
        └── route: auto-finalize OR create review_task
                │
                ▼
        Reviewer sees task in Review Queue (frontend)
                │
                ▼
        Reviewer approves / rejects / escalates
                │
                ▼
        Audit event persisted, case status updated
```
