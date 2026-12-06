# AUS FinOps AI Copilot Greenfield Rebuild Plan

**Date:** 2026-08-16

**Status:** Approved for development. Greenfield implementation is complete for the currently
implemented scope; Plan 09 readiness gates still control feature activation.

**Design Source of Truth:**
`docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`

## Decision

Build the approved product as a new, clean codebase. Do not continue to adapt the legacy project.

- Create a new standalone project at `aus-finops-ai-copilot-greenfield/`.
- Preserve `aus-finops-ai-copilot/`, its current dirty worktree, containers, local volumes, and
  migration records unchanged as historical implementation evidence only.
- Do not copy legacy application code, schemas, migrations, tests, Docker configuration, or
  credentials into the new project. Reuse only the confirmed design specification, ADR decisions,
  and test requirements after reauthoring them against the greenfield contracts.
- The new project has no legacy `policy`, `historical_case`, pgvector, generic retrieval endpoint,
  or legacy role hierarchy. The corresponding safety requirements are met by absence. Any future
  import from the old system is a separately approved data-migration project.
- This remains development-environment work. Production deployment, production-data import,
  traffic cutover, and rollback topology remain out of scope.

## Greenfield Architecture

The new project starts with one explicit monorepo and one source of truth for each concern:

```text
aus-finops-ai-copilot-greenfield/
  apps/api/                 FastAPI API and deterministic domain services
  apps/worker/              Celery workers, dispatchers, watchdogs, Milvus Worker
  apps/web/                 Next.js role-based workspace
  packages/contracts/       Pydantic and TypeScript-compatible API/domain contracts
  packages/agent_runtime/   LangGraph graph, Harness, agent contracts
  packages/retrieval/       Chunking, Retrieval Bundle, Milvus adapters
  packages/evaluation/      Protocol, Gold Set runners, signed reports
  packages/file_safety/     File signature, ClamAV, sanitizer and OCR contracts
  infrastructure/           Compose, MinIO/Milvus policy and development tooling
  docs/                     ADRs, runbooks, evaluation and API contracts
  tests/                    Unit, contract, integration, security, E2E and evaluation suites
```

PostgreSQL is the sole business truth. Redis/Celery only delivers work. Application MinIO stores
raw business files, while Milvus uses a separate internal MinIO. Milvus is the only active search
database and is rebuildable from PostgreSQL authority records. The new codebase implements exactly
the approved six-Agent architecture and five human roles; it does not inherit legacy equivalents.

## Implementation Sequence

Each plan is test-first, independently reviewable, and stops after its exit gate. A later plan may
consume only stable contracts published by prior plans.

| Plan | Greenfield deliverable | Exit evidence |
| --- | --- | --- |
| 01 | Reproducible monorepo, Compose development stack, PostgreSQL/Alembic baseline, five-role RBAC, trusted actor/resource scope, append-only audit, configuration versions, Kill Switch, experiment protocol and Milvus service-account contracts. | Clean install; migrations; authorization and four-eyes tests; Milvus/MinIO isolation checks; protocol validation. |
| 02 | Case, Conversation, Message, Turn and Run domain; single-active-Turn database constraint; transactional Outbox, dispatcher, lease, heartbeat, Watchdog, SSE cursor and PostgreSQL checkpoint integration. | Concurrency, duplicate delivery, crash recovery, cancellation and SSE reconnection tests. |
| 03 | Attachment admission limits, real ClamAV/CDR/OCR pipeline, page-level OCR quality only, source/page/Child/Parent models, `search_index_jobs`, Evidence Ledger and Milvus Worker for current Case attachments. | Real file-safety runtime; EICAR; Strong readback; source reconciliation; attachment readiness and Evidence safety tests. |
| 04 | Tenant policy and official-snapshot lifecycle, approvals and activation, versioned Milvus collections/Aliases, hybrid Dense/BM25/RRF retrieval, PostgreSQL authority validation, reranking and Retrieval Bundles. | Gold Set and hard-security reports; date/version/tenant rejection; no fallback provider; Alias approval and reconciliation checks. |
| 05 | Harness, Context Builder, Tool Gateway, Model Gateway, deterministic budgets, PostgreSQL checkpointer and exactly six structured-output Agents. | Agent allowlist, scope injection, schema, bounded-loop, budget, crash/idempotency and injection-defense tests. |
| 06 | Immutable Draft Versions, citation snapshots, compliance findings, deterministic diff, reviewer approval and DOCX/PDF export gates. | Unsupported-claim, policy-gap, hard-block, approval-invalidation and export-denial tests; Draft/Compliance Gold Set report. |
| 07 | Optional, default-disabled tenant historical-experience subsystem: candidate generation, privacy transformation, dual review, independent index, use tracking, suspension and withdrawal. | PII/re-identification hard sets; dual-review separation; immediate withdrawal denial; non-authoritative-use tests. |
| 08 | Role-specific web application: three-pane Case workspace, SSE recovery, attachment progress, Draft/Evidence/Compliance panels, review queues, management and audit views. | Browser E2E and accessibility checks; no unauthorized API request or restricted export control. |
| 09 | System acceptance evidence, reproducible developer installation, fault injection, Collection rebuild/Alias rollback, controlled feature enablement, runbooks and known-limitations documentation. | All agreed hard gates, evaluation hashes, capacity/UAT evidence and explicit user approval before any development feature is enabled. |

## Non-Negotiable Greenfield Rules

- Database migrations are additive and forward-fix only. There is no legacy schema migration in
  this project because there is no legacy data in it.
- No Agent writes business tables directly. All domain mutations use deterministic services and
  transactional boundaries.
- No public generic vector-search endpoint exists. Retrieval starts at Tool Gateway with trusted
  tenant/case/run/actor scope and ends with PostgreSQL authority hydration.
- No implementation invents model names, chunk sizes, search parameters, OCR thresholds, privacy
  thresholds, budgets, SLOs, quotas, or retention values. Unapproved capabilities remain closed.
- Real development integrations are required where the specification demands them. Test doubles
  validate local contracts but cannot be recorded as proof that a ClamAV, OCR, Milvus, or LLM
  dependency is deployed.
- Every completed plan updates `测试记录.md` and `错误记录.md` with actual command output,
  unresolved risks and the next dependency.

## Approval Checkpoints

1. Approve this strategy and the new project location before scaffold creation.
2. Review each completed Plan only after its declared self-checks have actual passing output.
3. Before Plan 07, reconfirm the still-undetermined privacy detection, quasi-identifier
   generalization, temporary pseudonym retention, privacy rescan cycle and re-identification risk
   threshold. Until then, the experience feature remains absent/disabled.
4. Before enabling any non-test development feature, review the Plan 09 evidence package.

## First Execution Batch After Approval

1. Create the new project repository and its own `AGENTS.md`, design reference, licensing,
   development README and clean dependency manifests.
2. Bootstrap API, worker and web applications without legacy runtime code.
3. Implement Plan 01 foundations by test-first vertical slices, beginning with the database,
   authorization model and audit/configuration contracts.
4. Report the Plan 01 self-check results for review before beginning Plan 02.
