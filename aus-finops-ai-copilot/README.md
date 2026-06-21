# AUS FinOps AI Copilot

Enterprise-grade AI complaint operations platform for Australian financial services.

Built as a production-oriented Applied AI engineering demonstration — not a demo, not a chatbot, not a single-file RAG script.

---

## What It Does

Internal staff at Australian financial institutions (banks, insurers, lenders, super funds) use this platform to handle customer complaints faster, more consistently, and with full auditability.

The system:

1. Ingests complaint cases and supporting evidence
2. Classifies and triages cases with risk scoring
3. Retrieves relevant internal policy, product terms, and historical case precedents via hybrid search
4. Runs a stateful LangGraph workflow to analyse the case and draft a compliant response
5. Verifies that every claim in the draft is backed by retrieved evidence (citation verification)
6. Routes high-risk cases to human review before any response leaves the system
7. Preserves immutable audit trails for every decision step

---

## Architecture

```
Frontend (Next.js / TypeScript)
    │
    ▼
API (FastAPI / Python)
    │
    ├── PostgreSQL + pgvector   (cases, documents, chunks, audit logs)
    ├── Redis                   (cache + Celery queue)
    ├── S3 / MinIO              (document and attachment storage)
    └── Worker (Celery)
            │
            └── LangGraph Workflow
                    ├── LangChain Tools (retrieval, citation validation)
                    └── LangSmith Tracing / Evaluation
```

See [`docs/architecture/overview.md`](docs/architecture/overview.md) for the full design.
See [`infrastructure/aws/architecture.md`](infrastructure/aws/architecture.md) for the AWS production target.

---

## Database ER Diagram

The schema is defined in [`apps/api/alembic/versions/0001_initial_schema.py`](apps/api/alembic/versions/0001_initial_schema.py). This diagram shows the main tables, columns, and relationships.

```mermaid
erDiagram
  TENANTS ||--o{ USERS : has
  TENANTS ||--o{ CASES : owns
  TENANTS ||--o{ DOCUMENTS : owns

  CASES ||--o{ CASE_EVENTS : has_timeline
  CASES ||--o{ CASE_ATTACHMENTS : has_files
  CASES ||--o{ WORKFLOW_RUNS : triggers
  CASES ||--o{ RETRIEVAL_LOGS : search_logs
  CASES ||--o{ CITATIONS : has
  CASES ||--o{ REVIEW_TASKS : needs_review

  DOCUMENTS ||--o{ DOCUMENT_VERSIONS : has_versions
  DOCUMENTS ||--o{ CHUNKS : split_into
  DOCUMENT_VERSIONS ||--o{ CHUNKS : contains

  WORKFLOW_RUNS ||--o{ WORKFLOW_STEPS : has_steps
  WORKFLOW_RUNS ||--o{ CITATIONS : produces
  WORKFLOW_RUNS ||--o{ REVIEW_TASKS : creates

  CHUNKS ||--o{ CITATIONS : supports_claim

  TENANTS {
    uuid tenant_id PK
    string name
    string abn
    string afsl_number
    boolean is_active
    text config
    datetime created_at
    datetime updated_at
  }

  USERS {
    uuid user_id PK
    uuid tenant_id FK
    string email
    string full_name
    enum role
    boolean is_active
    string hashed_password
    datetime created_at
    datetime updated_at
  }

  CASES {
    uuid case_id PK
    uuid tenant_id FK
    text complaint_text
    enum complaint_channel
    enum product_area
    enum status
    enum priority
    string customer_ref
    boolean is_vulnerable_customer
    boolean is_hardship_related
    string classification_category
    numeric classification_confidence
    numeric risk_score
    jsonb risk_flags
    boolean review_required
    uuid created_by
    uuid assigned_to
    uuid current_run_id
    jsonb metadata
    datetime created_at
    datetime updated_at
  }

  CASE_EVENTS {
    uuid event_id PK
    uuid case_id FK
    string event_type
    uuid actor_id
    jsonb payload
    datetime occurred_at
  }

  CASE_ATTACHMENTS {
    uuid attachment_id PK
    uuid case_id FK
    uuid tenant_id
    string filename
    string storage_path
    string content_type
    integer file_size_bytes
    string description
    uuid uploaded_by
    datetime created_at
    datetime updated_at
  }

  DOCUMENTS {
    uuid document_id PK
    uuid tenant_id FK
    string title
    string document_type
    string product_area
    string sensitivity
    string ingestion_status
    text ingestion_error
    uuid current_version_id
    uuid uploaded_by
    jsonb metadata
    datetime created_at
    datetime updated_at
  }

  DOCUMENT_VERSIONS {
    uuid version_id PK
    uuid document_id FK
    integer version_number
    string storage_path
    string original_filename
    string content_type
    integer file_size_bytes
    string checksum
    datetime effective_date
    string status
    datetime created_at
    datetime updated_at
  }

  CHUNKS {
    uuid chunk_id PK
    uuid document_id FK
    uuid version_id FK
    uuid tenant_id
    text content
    integer token_count
    vector embedding
    string document_title
    string document_type
    string product_area
    string section_title
    string section_number
    integer page_number
    string sensitivity
    string permission_scope
    boolean superseded
    jsonb metadata
    datetime created_at
    datetime updated_at
  }

  RETRIEVAL_LOGS {
    uuid log_id PK
    uuid tenant_id
    uuid case_id FK
    uuid run_id
    uuid user_id
    text query
    array document_types_filter
    string product_area_filter
    integer top_k_requested
    array returned_chunk_ids
    jsonb vector_scores
    jsonb rerank_scores
    integer latency_ms
    datetime created_at
  }

  WORKFLOW_RUNS {
    uuid run_id PK
    uuid case_id FK
    uuid tenant_id
    uuid triggered_by
    string status
    string current_node
    datetime started_at
    datetime completed_at
    array risk_flags
    boolean review_required
    string final_status
    text error_message
    string langsmith_run_id
    string langsmith_trace_url
    jsonb state_snapshot
    datetime created_at
    datetime updated_at
  }

  WORKFLOW_STEPS {
    uuid step_id PK
    uuid run_id FK
    integer step_order
    string node_name
    string status
    jsonb input_snapshot
    jsonb output_snapshot
    jsonb tool_calls
    datetime started_at
    datetime completed_at
    integer duration_ms
    text error
  }

  CITATIONS {
    uuid citation_id PK
    uuid case_id FK
    uuid run_id FK
    uuid draft_id
    uuid chunk_id FK
    text claim_text
    string source_document_title
    string source_section
    string source_document_type
    string support_type
    boolean verified
    text verification_note
    datetime created_at
  }

  REVIEW_TASKS {
    uuid task_id PK
    uuid case_id FK
    uuid run_id FK
    uuid tenant_id
    string status
    array risk_flags
    text escalation_reason
    uuid reviewer_id
    string action
    text comment
    text edited_draft
    datetime actioned_at
    datetime created_at
    datetime updated_at
  }

  AUDIT_LOGS {
    uuid log_id PK
    uuid tenant_id
    uuid actor_id
    string actor_role
    string action
    string object_type
    string object_id
    jsonb before_summary
    jsonb after_summary
    jsonb metadata
    string correlation_id
    datetime occurred_at
  }
```

Notes:

- `cases` is the central complaint record.
- `workflow_runs` and `workflow_steps` store AI workflow execution history.
- `citations` links AI draft claims to supporting document `chunks`.
- `review_tasks` stores human review decisions for high-risk cases.
- Some user references, such as `created_by`, `assigned_to`, and `triggered_by`, are logical relationships to `users.user_id` but are not all declared as database foreign keys in the initial migration.

---

## Repository Structure

```
aus-finops-ai-copilot/
├── apps/
│   ├── api/          FastAPI backend — REST API, service layer, auth boundary
│   ├── web/          Next.js frontend — case dashboard, evidence panel, review UI
│   └── worker/       Celery workers — document ingestion, workflow execution
├── packages/
│   ├── schemas/      Shared Pydantic schemas (LangGraph state, citations, etc.)
│   ├── prompts/      All LLM prompt templates
│   ├── shared/       Constants, utilities
│   └── evaluation/   Offline evaluation harness and dataset
├── infrastructure/
│   ├── docker/       Docker Compose for local development
│   ├── aws/          AWS production architecture docs
│   └── terraform/    (Phase 9+) IaC definitions
├── docs/
│   ├── architecture/ System design docs
│   ├── runbooks/     Operational runbooks
│   └── adr/          Architecture Decision Records
└── tests/            Integration and unit tests
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 15, React 19, TypeScript, Tailwind CSS |
| API | FastAPI, Pydantic v2, SQLAlchemy async |
| Database | PostgreSQL 16 + pgvector |
| Cache / Queue | Redis 7, Celery 5 |
| Object Storage | AWS S3 (local: MinIO) |
| AI Workflow | LangGraph, LangChain |
| Observability | LangSmith, structlog, CloudWatch |
| Deployment | Docker, ECS Fargate, Vercel |

---

## Local Development

### Prerequisites

- Docker Desktop
- Python 3.12+
- Node.js 22+

### Start infrastructure

```bash
cd infrastructure/docker
docker compose up -d postgres redis minio
```

### Run API

```bash
cd apps/api
cp .env.example .env    # fill in API keys
pip install -r requirements.txt
uvicorn app.main:app --reload
```

### Run frontend

```bash
cd apps/web
npm install
npm run dev
```

### Run worker

```bash
cd apps/worker
celery -A worker.celery_app:celery_app worker --queues=ingestion,workflow -l info
```

API docs available at: http://localhost:8000/docs
Frontend at: http://localhost:3000
MinIO Console: http://localhost:9001 (admin/admin)

---

## Implementation Phases

| Phase | Description | Status |
|---|---|---|
| 1 | Repository foundation and architecture skeleton | ✅ Complete |
| 2 | Core data model and persistence layer | Pending |
| 3 | Document ingestion and retrieval pipeline | Pending |
| 4 | Case intake and complaint operations | Pending |
| 5 | LangGraph workflow and agent tools | Pending |
| 6 | Draft response, citations, and grounding | Pending |
| 7 | Risk guardrails and human review workflow | Pending |
| 8 | Audit, observability, and LangSmith | Pending |
| 9 | Security hardening and RBAC | Pending |
| 10 | Evaluation suite and final documentation | Pending |

---

## Design Principles

**Agent scope is controlled.** The LangGraph agent decides what to retrieve, what evidence to use, and how to structure the draft. It does NOT control authorization, tenant scoping, audit log persistence, final citation validation policy, or release-to-customer permissions. Those live in deterministic backend code.

**Every claim must have evidence.** The citation verification step flags any draft claim not backed by retrieved evidence. Free-form unsupported generation is a build failure, not a warning.

**High-risk cases are gated.** Hardship, fraud indicators, legal threats, and vulnerable customer flags always route to human review before any response is finalized.

**Audit trails are immutable.** Audit log records are append-only. No delete or update operations exist on that table.

---

## License

Internal project — not for external distribution.
