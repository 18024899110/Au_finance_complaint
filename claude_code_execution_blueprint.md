# Claude Code Execution Blueprint
## Enterprise-Grade Project Build Guide
### Project: AUS FinOps AI Copilot
### Version: v1.0
### Audience: Claude Code
### Owner intent: Build a production-oriented applied AI system suitable for an Australian financial-services use case, not a student demo.

---

# 0. Primary instruction

You are implementing a real enterprise-grade applied AI platform for the Australian financial-services domain.

This project must be built as if it were intended for a real internal operations team inside a bank, insurer, lender, wealth platform, or fintech operating in Australia.

This is not a toy chatbot.
This is not a generic RAG demo.
This is not a single-file proof of concept.
This is not a portfolio landing page with fake backend logic.

You must prioritize:
- production-style architecture
- strong backend boundaries
- auditability
- human review workflows
- grounded responses with citations
- realistic security design
- maintainable repository structure
- clear phased delivery
- robust documentation
- deployability on AWS
- engineering decisions that would survive a code review

The final result must clearly demonstrate the capabilities of an Applied AI Engineer / AI Applications Engineer.

---

# 1. Project definition

Build:

AUS FinOps AI Copilot  
An enterprise-grade complaint operations and compliance-grounded response drafting platform for Australian financial services.

The system helps internal staff handle customer complaints by:
1. ingesting complaint cases and attached evidence
2. classifying and triaging cases
3. retrieving relevant internal policy, product terms, and historical case references
4. using an agentic workflow to analyze the case
5. drafting a compliant response with evidence citations
6. validating citation grounding and policy support
7. routing high-risk cases to human review
8. preserving audit trails for every decision step

---

# 2. Business context

This project should resemble a platform that could realistically be used by internal staff in:
- banks
- insurers
- lenders
- superannuation administrators
- wealth-management operations teams
- regulated fintechs

The business outcome is to reduce complaint handling time while improving consistency, evidence grounding, and auditability.

The product should reflect:
- regulated environment constraints
- structured operational workflows
- strict access boundaries
- review and escalation patterns
- enterprise UI expectations

---

# 3. Core technical expectations

You must use:
- Python
- FastAPI
- PostgreSQL
- Redis
- pgvector
- LangChain
- LangGraph
- AWS-oriented architecture
- React / Next.js frontend
- TypeScript
- LangSmith integration
- structured logging
- deterministic backend controls around the agent

Do not substitute these away unless there is a strong implementation reason.

---

# 4. Architecture principles

Use this design philosophy:

## 4.1 LangGraph is the workflow backbone
Use LangGraph to orchestrate the stateful complaint-handling workflow.

The graph should model:
- ingest
- redact
- classify
- retrieve
- analyze
- draft
- verify
- risk-check
- human-review routing
- finalize

## 4.2 LangChain is used for tool wiring and model integration
Use LangChain for:
- tool definitions
- retriever abstractions where helpful
- prompt templates
- structured outputs
- model provider integration
- output schema validation

## 4.3 LangSmith is for observability and evaluation
Use LangSmith for:
- tracing
- run inspection
- tool-call visibility
- dataset evaluation
- workflow debugging

## 4.4 Agent scope must be controlled
The agent may decide:
- what information it needs
- what retrieval tools to call
- whether additional evidence is required
- whether there is policy ambiguity
- whether a case should be escalated

The agent must not control:
- authorization
- tenant scoping
- row-level filtering enforcement
- final audit log persistence
- final hard citation validation policy
- release-to-customer permissions
- document security classification enforcement

Those must stay in deterministic backend code.

---

# 5. Product scope

## 5.1 Required user-facing capabilities

### A. Complaint Intake Workspace
Internal operator can:
- create a new complaint case
- paste complaint text
- upload supporting files
- add metadata such as product line, complaint channel, urgency, vulnerability indicators

### B. Complaint Triage View
System shows:
- complaint category
- risk flags
- likely product area
- summary
- SLA priority
- need-for-review indicators

### C. Knowledge Evidence Panel
User can inspect:
- retrieved policy excerpts
- terms and conditions excerpts
- historical precedent excerpts
- citations used in the response draft

### D. Draft Response Workspace
System generates:
- structured case summary
- findings
- recommended response draft
- citations linked to supporting evidence
- confidence/risk indicators

### E. Review & Escalation Workflow
Supervisor or reviewer can:
- approve
- reject
- request redraft
- edit draft
- mark as escalate-to-specialist
- leave review notes

### F. Audit / Run Trace View
For internal inspection, system should preserve:
- graph run status
- tools called
- documents retrieved
- citations selected
- model outputs
- reviewer actions

---

# 6. Functional requirements

## 6.1 Complaint ingestion
Support:
- raw text submission
- uploaded PDF / DOCX / TXT / email-like inputs
- metadata capture
- case creation and status tracking

## 6.2 PII handling
Implement:
- PII scan on intake
- redaction before indexing
- masked display by default in traces/logs
- role-gated display for sensitive content

## 6.3 Document ingestion for knowledge base
Support:
- internal policy docs
- product documents
- complaint templates
- historical resolved cases
- version tracking
- chunking with metadata
- embeddings generation
- hybrid retrieval readiness

## 6.4 Retrieval
Implement:
- vector search via pgvector
- keyword/BM25-style search fallback or hybrid strategy
- reranking stage
- permission-aware filtering
- source metadata returned with chunks

## 6.5 Agentic analysis
The workflow should:
- classify complaint
- determine which tools to call
- retrieve policy and evidence
- synthesize findings
- produce structured draft output
- pass through citation verification
- pass through risk checks
- route to review if needed

## 6.6 Citation verification
System must verify:
- every important claim in the draft is backed by retrieved evidence
- citations reference allowed documents
- citations point to exact chunks or source spans
- unsupported claims are flagged

## 6.7 Human-in-the-loop
High-risk cases must be review-gated.

Examples:
- hardship
- vulnerable customers
- fraud indicators
- legal threats
- regulator escalation risk
- insufficient evidence
- policy conflict

## 6.8 Audit logging
Persist:
- case lifecycle events
- workflow events
- retrieval logs
- tool calls
- review actions
- decision changes
- timestamps
- user identity where relevant

---

# 7. Non-functional requirements

The system must be built to reflect enterprise standards.

## 7.1 Maintainability
- clean modular repository structure
- typed interfaces
- explicit schemas
- environment-based configuration
- migration support
- testable services

## 7.2 Reliability
- retries for async tasks
- idempotent ingestion where possible
- error boundaries around workflow nodes
- failure-safe review routing

## 7.3 Security
- RBAC
- tenant-aware boundaries
- secrets not hardcoded
- secure file handling
- sensitive log minimization

## 7.4 Observability
- structured logs
- metrics-ready design
- trace IDs or correlation IDs
- LangSmith tracing
- health endpoints

## 7.5 Deployability
- Dockerized services
- environment-specific config
- AWS deploy-ready design
- clear README and ops docs

---

# 8. Repository structure requirement

Create a clean monorepo or clearly separated multi-app repo.

Recommended structure:

aus-finops-ai-copilot/
  apps/
    api/
    web/
    worker/
  packages/
    shared/
    prompts/
    schemas/
    evaluation/
  infrastructure/
    docker/
    aws/
    terraform/
  docs/
    architecture/
    runbooks/
    adr/
  scripts/
  tests/

## 8.1 apps/api
FastAPI service for:
- REST APIs
- workflow triggering
- auth boundary
- retrieval services
- citation validation service
- review actions

## 8.2 apps/web
Next.js frontend for:
- case dashboard
- case detail page
- evidence panel
- response draft page
- reviewer actions
- run trace summary

## 8.3 apps/worker
Background jobs for:
- document ingestion
- embedding generation
- indexing
- async processing
- scheduled evaluation jobs

## 8.4 packages/shared
Shared constants, types, utility functions.

## 8.5 packages/prompts
Prompt templates, schema-guided system prompts, agent prompt components.

## 8.6 packages/schemas
Pydantic models, TypeScript shared types if desired, response schemas.

## 8.7 packages/evaluation
Offline test cases, evaluation harness, regression datasets, scoring utilities.

---

# 9. Backend implementation requirements

## 9.1 FastAPI
Implement clear routers for:
- auth/session placeholder or mock enterprise auth boundary
- cases
- documents
- retrieval
- workflow runs
- reviews
- admin/evaluation

## 9.2 Service layer
Do not write all logic inside route handlers.
Implement separate service modules:
- case_service
- document_service
- retrieval_service
- workflow_service
- review_service
- audit_service
- evaluation_service

## 9.3 Database
Use PostgreSQL for core data.

Tables should include, at minimum:
- tenants
- users
- roles
- cases
- case_events
- documents
- document_versions
- chunks
- retrieval_logs
- workflow_runs
- workflow_steps
- citations
- review_tasks
- audit_logs

## 9.4 Vector storage
Use pgvector integrated with PostgreSQL.
Chunk records should include:
- chunk id
- document id
- version id
- content
- embedding
- token count
- source metadata
- classification
- permission scope

## 9.5 Migrations
Use Alembic.
All schema changes must be migration-backed.

---

# 10. Frontend implementation requirements

The UI must look like a business tool, not a hackathon demo.

## 10.1 Pages
At minimum include:
- dashboard
- case list
- case detail
- review queue
- document library
- admin/evaluation page

## 10.2 Case detail page
Must show:
- case metadata
- complaint summary
- AI findings
- evidence panel
- response draft
- citation list
- risk flags
- review status
- event timeline

## 10.3 Design
Use a clean enterprise style:
- restrained colors
- practical spacing
- card/grid layout
- tables where helpful
- filter/search controls
- meaningful status chips
- no flashy gimmicks

---

# 11. LangGraph workflow specification

You must implement a real graph, not just say you used LangGraph.

Suggested nodes:
1. ingest_case
2. redact_sensitive_data
3. classify_case
4. plan_evidence_retrieval
5. retrieve_policy_docs
6. retrieve_case_precedents
7. rerank_evidence
8. analyze_case
9. draft_response
10. verify_citations
11. run_risk_guardrails
12. route_review
13. finalize_case

## 11.1 Workflow state
Define a typed graph state object containing at least:
- case_id
- tenant_id
- user_id
- complaint_text
- redacted_text
- case_summary
- case_classification
- retrieved_evidence
- reranked_evidence
- analysis_findings
- draft_response
- citations
- unsupported_claims
- risk_flags
- review_required
- final_status
- execution_metadata

## 11.2 Interrupt/review handling
Support interruption or checkpoint-friendly design for human review transitions.

## 11.3 Tool usage
At minimum, the graph/agent must use tools such as:
- search_policy_documents
- search_product_terms
- search_historical_cases
- get_case_metadata
- validate_citations
- risk_score_case

---

# 12. Retrieval and grounding requirements

## 12.1 Chunking
Use chunking designed for enterprise docs.
Do not use naive tiny chunks without metadata.

Each chunk should retain:
- title
- section
- source document
- version
- sensitivity label
- product domain
- policy type

## 12.2 Search strategy
Prefer:
- hybrid retrieval
- metadata filtering
- reranking
- top-k tuning

## 12.3 Grounded generation
Every generated recommendation should carry:
- evidence references
- source metadata
- confidence or support indicators

Do not return free-form unsupported answers.

---

# 13. Evaluation requirements

This project must include evaluation, not just implementation.

## 13.1 Offline evaluation suite
Create a dataset of realistic complaint scenarios.
Each scenario should include:
- complaint text
- expected category
- expected evidence type
- expected review routing behavior
- expected citation support properties

## 13.2 Evaluation metrics
Track at least:
- classification accuracy
- retrieval relevance
- citation precision
- unsupported claim rate
- review routing correctness
- average response generation latency

## 13.3 LangSmith
Integrate LangSmith for:
- traces
- run comparison
- evaluation experiments
- debugging workflow quality

---

# 14. AWS deployment target design

Design for AWS even if all cloud infra is not fully provisioned immediately.

Target architecture:
- frontend on Vercel or AWS frontend hosting
- API on ECS Fargate or EKS
- workers on ECS or container jobs
- RDS PostgreSQL
- ElastiCache Redis
- S3 document storage
- SQS for async processing
- Secrets Manager
- CloudWatch logs/metrics
- KMS encryption design
- ALB + WAF conceptually documented

You may implement locally first but must document production deployment design.

---

# 15. Security and compliance realism

Even if simplified, the project must show strong enterprise thinking.

Implement or explicitly design for:
- RBAC
- tenant separation
- secure file upload flow
- PII minimization
- masked traces/logs
- immutable audit events
- versioned documents
- reviewer accountability

Do not expose raw unrestricted document data through the model.

---

# 16. Documentation requirements

You must produce documentation throughout the build.

Required docs:
- root README
- architecture overview
- ADRs for major choices
- local development guide
- environment variables guide
- API overview
- data model overview
- workflow explanation
- evaluation guide
- deployment guide
- operational runbook

---

# 17. Phase-by-phase execution plan

Implement in phases.

Do not jump to polish before foundation.
Do not produce placeholder-only code.

## Phase 1 — Repository foundation and architecture skeleton

### Objective
Create the repository, app boundaries, core config, base schemas, and initial docs.

### Deliverables
- repository structure created
- backend FastAPI app scaffold
- frontend Next.js app scaffold
- worker scaffold
- shared schemas package
- Docker setup for local development
- PostgreSQL + Redis local compose setup
- root README
- architecture doc
- initial ADRs
- base environment configuration
- linting/formatting/test setup

### Acceptance criteria
- project boots locally
- API health endpoint works
- frontend runs
- worker runs
- docker compose starts dependencies
- architecture docs explain the intended production system
- codebase looks production-oriented from the start

### Explicit instruction
Do not implement toy example endpoints only.
The scaffolding itself must reflect realistic boundaries.

## Phase 2 — Core data model and persistence layer

### Objective
Implement core PostgreSQL schema and repositories.

### Deliverables
- SQLAlchemy models or equivalent
- Alembic migrations
- repositories or data access layer
- seed scripts
- tables for cases/documents/chunks/workflow_runs/reviews/audit_logs
- pgvector integration

### Acceptance criteria
- migrations run cleanly
- database schema supports future workflow
- seed data can populate realistic records
- vector storage path is ready
- audit/event tables exist

### Explicit instruction
Do not leave the DB as an afterthought.
Data design is part of the product credibility.

## Phase 3 — Document ingestion and retrieval pipeline

### Objective
Implement enterprise-style ingestion, chunking, embeddings, indexing, and search.

### Deliverables
- file upload API
- S3-compatible local abstraction or filesystem abstraction
- document parsing pipeline
- chunking logic with metadata
- embeddings generation pipeline
- vector indexing
- keyword search or hybrid search support
- reranking service
- retrieval service abstraction

### Acceptance criteria
- documents can be uploaded and indexed
- chunks retain source metadata
- retrieval returns relevant ranked evidence
- retrieval logs are persisted
- system is ready for grounded generation

### Explicit instruction
Do not build naive “upload and chat with PDF.”
Build reusable ingestion and retrieval services.

## Phase 4 — Case intake and complaint operations domain

### Objective
Implement the complaint case model and operator workflow.

### Deliverables
- create case API
- update case API
- attach files to case
- case status model
- case timeline
- basic dashboard and case list
- case detail page

### Acceptance criteria
- internal operator can create and inspect cases
- metadata is persisted cleanly
- event timeline is visible
- uploaded evidence is linked to case records

### Explicit instruction
The UI should already feel like an internal ops tool.

## Phase 5 — LangGraph workflow and agent tools

### Objective
Implement the actual agentic complaint analysis workflow.

### Deliverables
- typed LangGraph state
- graph nodes
- tool definitions via LangChain
- workflow execution service
- model integration
- prompt package
- structured output schemas
- run persistence

### Acceptance criteria
- a complaint case can trigger the workflow
- graph executes through real nodes
- tools are called through an agentic mechanism where appropriate
- outputs are structured and persisted
- workflow history can be inspected

### Explicit instruction
Do not fake LangGraph usage.
Implement a real graph with state transitions.

## Phase 6 — Drafting, citations, and grounding checks

### Objective
Ensure generated output is evidence-backed and inspectable.

### Deliverables
- draft response generation
- citation schema
- evidence-to-claim mapping
- unsupported-claim detection
- citation verification node/service
- evidence panel on frontend

### Acceptance criteria
- generated draft contains citations
- unsupported claims are flagged
- users can inspect source evidence
- final output is visibly grounded

### Explicit instruction
This phase is essential.
Grounding quality is one of the main signals of engineering maturity.

## Phase 7 — Risk guardrails and human review workflow

### Objective
Add realistic review gating and case escalation.

### Deliverables
- risk scoring/flagging rules
- review task creation
- review queue page
- approve/reject/request-redraft actions
- reviewer comments
- workflow branching based on review

### Acceptance criteria
- risky cases are routed correctly
- reviewer actions are persisted
- workflow can resume after review
- audit history reflects review decisions

### Explicit instruction
Do not make the system auto-send everything.
Show controlled AI deployment.

## Phase 8 — Auditability, observability, and LangSmith integration

### Objective
Make the system inspectable and production-like.

### Deliverables
- LangSmith traces integrated
- structured logging
- workflow run logs
- correlation IDs
- basic metrics surfaces or documented hooks
- audit log UI or admin view

### Acceptance criteria
- model/tool runs are traceable
- audit trail is queryable
- failures can be debugged
- run metadata is preserved

### Explicit instruction
Observability is not optional.
This is one of the most important differences between demo and enterprise software.

## Phase 9 — Security hardening and enterprise polish

### Objective
Improve realism and operational trust.

### Deliverables
- RBAC model
- protected endpoints
- masked fields in logs and traces
- basic tenant scoping
- secure configuration handling
- document versioning improvements
- admin controls where appropriate

### Acceptance criteria
- role boundaries exist
- sensitive data exposure is reduced
- architecture docs reflect security assumptions
- system looks credible in a security-conscious environment

## Phase 10 — Evaluation, benchmark suite, and final production documentation

### Objective
Make the project interview-ready and enterprise-credible.

### Deliverables
- evaluation dataset
- evaluation scripts
- benchmark results
- README upgrades
- deployment guide
- architecture diagrams or markdown diagrams
- runbook
- final backlog of future enhancements

### Acceptance criteria
- project includes measurable quality signals
- README explains business value and engineering design
- deploy docs exist
- interviewer can understand the system quickly
- repository is polished enough to present

---

# 18. Mandatory coding standards

You must:
- use type hints
- keep modules reasonably small
- write clear docstrings where valuable
- separate API, services, models, workflows, and prompts
- use environment variables properly
- include tests for important logic
- avoid giant god files
- avoid excessive mock-only placeholders

---

# 19. What to avoid

Do not do the following:
- do not turn this into a generic chatbot
- do not build a single /chat endpoint and call it complete
- do not skip persistence
- do not skip citations
- do not skip review workflow
- do not over-centralize logic in prompt strings
- do not let the agent control security boundaries
- do not fake enterprise architecture with only README text
- do not use hardcoded data everywhere
- do not produce a flashy but shallow UI
- do not optimize for “looks finished” over actual backend substance

---

# 20. Definition of success

The finished project should make a strong interviewer believe:
1. this candidate understands enterprise applied AI, not just demos
2. this candidate knows when to use agents and when not to
3. this candidate can build real product architecture with LangChain/LangGraph
4. this candidate understands grounding, citations, review, auditability, and observability
5. this candidate can ship full-stack AI systems suitable for regulated environments

---

# 21. Required working style for Claude Code

Execute phase by phase.

For each phase:
1. implement the required functionality
2. create or update documentation
3. keep the repository coherent
4. summarize what was completed
5. list any known gaps
6. propose the next concrete implementation steps

Do not rush to phase 10.
Do not silently skip difficult requirements.

When tradeoffs appear:
- choose realism over shortcuts
- choose maintainability over cleverness
- choose inspectability over magic
- choose explicit system boundaries over vague abstractions

---

# 22. First task to start with

Start from Phase 1 only.

For Phase 1:
- initialize the repo structure
- scaffold backend/frontend/worker
- set up local infra
- create the first architecture docs
- create the shared schema package
- set up formatting, typing, and test tooling
- prepare the project for the next phase cleanly

At the end of Phase 1, output:
- what files/directories were created
- what architectural decisions were made
- how to run the project locally
- what remains for Phase 2

Do not skip directly to implementation of the full workflow.

---

# 23. Optional stretch features after core completion

Only after the core project is strong, you may optionally add:
- regulator rule mapping view
- SLA breach alerts
- active learning from reviewer edits
- admin benchmark dashboard
- multi-tenant admin console
- document lifecycle retention policies
- incident runbook simulation
- red-team evaluation harness

These are secondary to core enterprise quality.

---

# 24. Final reminder

This project must look like something a strong applied AI engineer built for a real internal financial operations environment.

It must demonstrate:
- full-stack engineering
- agent orchestration maturity
- grounded generation quality
- production-aware system design
- enterprise documentation discipline

Build it accordingly.
