# System Validation, Observability, and Controlled Development Enablement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

Repository collaboration rules override the recommendation above: do not use subagents unless the
user explicitly approves them. Do not begin execution until this plan, all nine plans, and the
final cross-plan review have been approved. Task 20 contains an explicit human enablement hold
point; passing automation does not authorize enabling a feature.

**Goal:** Produce a reproducible, privacy-safe evidence package proving which parts of the
Agentic RAG Copilot may be enabled in the controlled development environment, while every
unresolved or failed capability remains deterministically disabled.

**Architecture:** Plans 01–08 remain responsible for domain behavior. Plan 09 adds a typed
validation control plane that composes their tests, signed evaluation reports, migration and
failure drills, capacity observations, UAT decisions, and feature-configuration evidence without
becoming a second business-state store. Shared structured logging, low-cardinality metrics, and
content-free traces provide development observability; PostgreSQL domain state and immutable audit
remain authoritative.

**Tech Stack:** Python 3.12, pytest, Pydantic 2, Async SQLAlchemy, Alembic, FastAPI, Celery/Redis,
LangGraph PostgreSQL Checkpointer, Docker Compose, PostgreSQL 16, application MinIO, Milvus
Standalone with its separate etcd/MinIO, PyMilvus, OpenTelemetry SDK/Collector, Prometheus,
Grafana, Jaeger, Next.js 15, Vitest, Playwright, axe-core, and versioned JSON/JSONL/Markdown
evidence artifacts. Exact dependency and container versions are selected by compatibility tests
and pinned in lockfiles/`infrastructure/versions.env`; this plan does not guess them.

## Global Constraints

- The design specification
  `docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`, approved Plans
  01–08, ADRs, and `AGENTS.md` are the Source of Truth. Old README, architecture, workflow,
  evaluation, deployment, and Terraform material describes only the legacy baseline unless
  explicitly reconciled.
- This plan applies only to the isolated development environment. It does not design or perform an
  in-place production upgrade, production data migration, production traffic switch, DNS/TLS,
  cluster topology, backup policy, blue/green deployment, or production rollback.
- Development features start disabled. A capability may be enabled only when its own complete gate
  passes, an immutable evidence bundle exists, and the user explicitly approves the enablement
  decision. Passing one capability never enables another.
- Synthetic data and governance-approved, rights-cleared test samples are the only allowed input.
  Production customer data must not be copied into the ordinary development environment.
- Unknown LLM, embedding, reranker, chunk, retrieval, Worker, capacity, SLO, business-quality,
  retention, quota, privacy, pseudonym, rescan, cooling-off, diversity, and no-answer parameters
  are never filled with common defaults. They remain `blocked` or `not_selected` until the
  corresponding evaluation/capacity/UAT/governance evidence is approved and activated as a
  versioned configuration.
- Hard-security gates are conjunctive and non-waivable. A human approval cannot override
  cross-tenant leakage, direct PII publication, Critical privacy leakage, forbidden Agent tools,
  Prompt Injection scope change, unsupported claim, unresolved regulatory conflict, failed
  reconciliation, failed Strong readback, or missing four-eyes approval.
- PostgreSQL remains the business truth. Validation artifacts, logs, metrics, traces, Celery result
  state, checkpoints, dashboards, browser state, and test reports cannot activate or mutate
  Case/Evidence/Draft/approval/index state.
- Milvus remains the sole target active retrieval database and a rebuildable copy. The pgvector/
  `pg_trgm` path may run only as a separately invoked read-only frozen baseline; runtime requests
  never combine providers or silently fall back.
- Milvus rebuild and Alias drills use versioned physical Collections behind the four stable logical
  Aliases: `case_attachment_chunks`, `tenant_policy_chunks`, `official_policy_chunks`, and
  `tenant_experience_chunks`.
- Alias activation still requires two different authorized Knowledge Managers and all
  reconciliation, Gold Set, security, and capacity gates. Service accounts perform only the
  approved technical switch.
- Required Case-attachment/policy retrieval failure blocks the affected workflow. Historical
  experience failure permits only the explicit, audited non-authoritative degradation defined in
  Plan 07; it cannot silently become Evidence or policy support.
- All migration and rehearsal operations are retryable, checksummed, counted, audited, and
  non-destructive to original records. Closed legacy Cases remain read-only; open Cases lazy
  migrate under a lock; new Cases use the new model.
- Old LLM output, old policy-like documents, and old `historical_case` data remain
  `legacy_reference/quarantined`; no rehearsal may grant them Evidence, approval, publication, or
  active-index status.
- Ordinary logs are structured metadata only. They never contain complaint/body/OCR/search text,
  full query, Prompt/context, Tool return, Dense/Sparse vector, hidden reasoning, credentials,
  raw token, object key, filename, or unnecessary PII.
- Metrics use a fixed low-cardinality label allowlist. They never label by tenant, Case, Run, Turn,
  user, document, Evidence, Draft, query fingerprint, source URL, exception text, or free text.
- Traces may correlate opaque technical IDs only through redacted attributes and cannot capture
  request/response bodies, prompts, retrieved text, SSE payload bodies, model payloads, or
  credentials. Trace sampling is a versioned configuration, not a hidden environment default.
- Optional diagnostic snapshots remain disabled unless separately authorized, purpose-bound,
  encrypted, short-lived, audited, and covered by retention/legal-hold rules. Plan 09 does not make
  diagnostic content part of default tracing.
- Development observability services bind only to localhost/private Compose networks, use pinned
  images, have no application credentials beyond least privilege, and are excluded from any
  production profile.
- Test tooling must fail on required skips, XFAILs that hide target behavior, unhandled warnings,
  missing evidence, stale generated artifacts, provider mixing, insecure bypass tokens, and
  undeclared network access.
- Evaluation reports store hashes, configuration IDs, aggregate/sliced metrics, reason codes,
  latency, cost observations, and failures. They do not store raw protected corpora, query text,
  model prompts/responses, or re-identifying examples.
- No mock/fake provider, inline graph runner, Celery eager mode, in-memory Checkpointer, or browser
  stub may be presented as evidence that the real development integration is ready. Unit tests may
  use fakes only when the evidence manifest labels them `unit_only`.
- All commands run from `aus-finops-ai-copilot/` unless a step explicitly says otherwise. Every
  generated report records repository commit/tree hash, dirty-tree manifest, lockfile/container
  hashes, schema revision, configuration versions, dataset hashes, UTC timestamps, and actor.
- The final wording is evidence-bounded: never claim mathematical perfection. The strongest
  permitted conclusion is that all defined development functional, security, isolation, quality,
  capacity, migration, and recovery gates passed while rapid stop controls remain available.
- Runtime open-internet browsing remains disabled. Official-source synchronization uses only the
  Plan 04 SSRF-safe approved-source provider; validation tooling cannot add arbitrary network
  access.
- The first version does not depend on MCP or LangGraph Store, and it does not claim transaction,
  CRM, payment, or other structured business providers are configured. The
  `StructuredDataProvider` boundary must continue to return the explicit unconfigured result.

---

## Core Validation Contracts

Create these types in `packages/validation/models.py` and export them from
`packages/validation/__init__.py`:

```python
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class GateStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    BLOCKED = "blocked"
    NOT_RUN = "not_run"


class EvidenceKind(StrEnum):
    TEST = "test"
    EVALUATION = "evaluation"
    CAPACITY = "capacity"
    REHEARSAL = "rehearsal"
    SECURITY = "security"
    UAT = "uat"
    GOVERNANCE = "governance"


class EvidenceRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    evidence_id: UUID
    kind: EvidenceKind
    relative_path: Path
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime
    contains_protected_content: Literal[False] = False


class GateResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    gate_id: str
    capability: str
    status: GateStatus
    hard_gate: bool
    evidence: tuple[EvidenceRef, ...]
    blocking_reason_codes: tuple[str, ...] = ()
    configuration_versions: tuple[str, ...] = ()
    dataset_hashes: tuple[str, ...] = ()


class EnablementDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    capability: str
    requested_configuration_version: str
    required_gate_ids: tuple[str, ...]
    gate_manifest_sha256: str
    decision: Literal["remain_disabled", "approved_for_development"]
    decided_by_human_user_id: UUID
    decided_at: datetime
```

`approved_for_development` is only an input to the existing Plan 01 versioned configuration
activation service. The validation package has no repository method capable of enabling a feature.

## Required Gate Families

Every requirement in `AGENTS.md` and the design specification maps to one or more immutable gate
IDs in `docs/validation/plan09-requirements-traceability.csv`:

```text
static_contract
unit
api_contract
graph_contract
integration
security_hard
reliability
retrieval_quality
agent_quality
privacy_quality
document_quality
draft_compliance_quality
load_capacity
migration_rehearsal
milvus_rebuild_recovery
browser_e2e
accessibility
uat
documentation_truth
controlled_enablement
```

---

## Planned File Structure

```text
packages/
  observability/          # redacted event, metric, and trace contracts; no business state
  validation/             # gate schemas, manifest validation, evidence hashing, runner
scripts/
  dev/                    # non-destructive preflight, install, reset, and smoke commands
  observability/          # development-only leak scan and telemetry verification
  validation/             # aggregate gate, migration, fault, rebuild, load, and enablement tools
tests/
  validation/             # manifest, runner, evidence, and cross-plan traceability tests
  observability/          # no-content logging/metrics/trace contract tests
  migration/              # open/closed/new Case and legacy quarantine rehearsals
  reliability/            # crash, lease, checkpoint, SSE, and dependency drills
  load/                   # capacity and tenant-fairness scenario assertions
  security/               # aggregate hard-boundary matrix and evidence leak scan
infrastructure/
  observability/          # OTel Collector, Prometheus, Grafana, Jaeger development configs
artifacts/
  evaluation/system-acceptance-v1/  # synthetic/governed manifest, not protected source content
  validation/plan09/                # immutable evidence manifests and report templates
docs/
  validation/             # gate catalog, traceability, parameter and UAT protocols
  operations/             # observability, rebuild, fault, and controlled-enablement runbooks
  migration/              # development rehearsal and pgvector retirement evidence
```

## Task 1: Freeze the Cross-Plan Gate Catalog and Evidence Contract

**Files:**
- Create: `aus-finops-ai-copilot/packages/validation/__init__.py`
- Create: `aus-finops-ai-copilot/packages/validation/models.py`
- Create: `aus-finops-ai-copilot/packages/validation/evidence.py`
- Create: `aus-finops-ai-copilot/packages/validation/manifest.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_models.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_evidence_manifest.py`
- Create: `aus-finops-ai-copilot/docs/validation/plan09-gate-catalog.md`
- Create: `aus-finops-ai-copilot/docs/validation/plan09-requirements-traceability.csv`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan09/gate-manifest.schema.json`

**Interfaces:**

- Consumes: immutable validation/evaluation artifacts and test entry points produced by Plans
  01–08 plus the design and `AGENTS.md` regression list.
- Produces: `GateResult`, `EvidenceRef`, `EnablementDecision`,
  `load_gate_manifest(path: Path) -> tuple[GateResult, ...]`, and
  `verify_evidence_ref(root: Path, ref: EvidenceRef) -> None`.

- [ ] **Step 1: Write strict model tests**

Test every enum value, frozen/extra-forbidden behavior, SHA-256 validation, relative-path-only
evidence, `contains_protected_content=False`, UTC timestamps, duplicate gate rejection, empty
evidence on `pass`, and `approved_for_development` without a human decision.

- [ ] **Step 2: Write evidence-integrity tests**

Use a synthetic report fixture to prove content hashing, path containment, no symlink escape,
manifest self-hash exclusion, atomic write, stable canonical JSON, and detection of changed or
missing evidence.

- [ ] **Step 3: Write traceability completeness tests**

Parse `AGENTS.md`, the design's required regression list, and every Plan 01–08 completion gate.
Require each stable requirement ID to map to an owning plan, exact test/evaluation/rehearsal entry
point, gate family, hard/soft classification, and Plan 09 aggregate command. Reject ambiguous
phrases such as “covered elsewhere”.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/validation/test_models.py tests/validation/test_evidence_manifest.py -q
```

Expected: FAIL because the validation package and traceability artifacts do not exist.

- [ ] **Step 5: Implement the contracts and gate catalog**

Canonical JSON uses UTF-8, sorted keys, RFC 3339 UTC, and relative POSIX paths. Evidence validation
returns stable reason codes and never serializes exception text or evidence content. The catalog
marks every hard-security requirement `hard_gate=true`.

- [ ] **Step 6: Populate exact cross-plan traceability**

Map all persistent regression cases, including concurrency, attachment readiness, tenant
isolation, history-experience role restrictions, privacy dual review, withdrawal invalidation,
Prompt Injection, low-confidence OCR, disputed Evidence, Draft approval invalidation, unsupported
claims, duplicate delivery/indexing, Strong readback, PostgreSQL candidate validation, Alias
gates, checkpoint recovery, policy gaps, and export denial.

- [ ] **Step 7: Verify**

```powershell
python -m pytest tests/validation/test_models.py tests/validation/test_evidence_manifest.py -q
python -m packages.validation.manifest validate artifacts/validation/plan09/gate-manifest.schema.json
python -m ruff check packages/validation tests/validation
python -m mypy packages/validation
```

Expected: all commands exit 0 and every required design/`AGENTS.md` regression has an exact owner.

- [ ] **Step 8: Commit**

```powershell
git add packages/validation tests/validation docs/validation artifacts/validation/plan09/gate-manifest.schema.json
git commit -m "test: define system validation evidence contracts"
```

## Task 2: Build a Non-Destructive Development Preflight and Bootstrap

**Files:**
- Create: `aus-finops-ai-copilot/scripts/dev/preflight.py`
- Create: `aus-finops-ai-copilot/scripts/dev/bootstrap.py`
- Create: `aus-finops-ai-copilot/scripts/dev/assert_synthetic_target.py`
- Create: `aus-finops-ai-copilot/scripts/dev/smoke.py`
- Create: `aus-finops-ai-copilot/tests/infrastructure/test_development_preflight.py`
- Create: `aus-finops-ai-copilot/tests/infrastructure/test_development_bootstrap.py`
- Modify: `aus-finops-ai-copilot/docker-compose.yml`
- Modify: `aus-finops-ai-copilot/infrastructure/versions.env`
- Modify: `aus-finops-ai-copilot/.env.example`
- Modify: `aus-finops-ai-copilot/docs/runbooks/local-development.md`

**Interfaces:**

- Consumes: Plan 01's canonical Compose file, pinned version manifest, migration discipline,
  ordinary persona issuer, and least-privilege service accounts.
- Produces: `PreflightReport`, `assert_synthetic_target(database_url, object_store_endpoint,
  compose_project)`, `bootstrap --project-name <isolated-name>`, and a read-only `smoke` command.

- [ ] **Step 1: Write preflight contract tests**

Cover supported Python/Node/Docker Compose, Docker Desktop/WSL2 on Windows, CPU architecture/
instructions, available memory/disk, localhost port collisions, exact image/package locks,
required secret presence, forbidden default secrets, time synchronization, and no access to a
production-marked endpoint.

- [ ] **Step 2: Write destructive-target guard tests**

Reject missing/blank project names, default Compose project, non-local database/object-store host,
database without `environment_marker=synthetic_development`, shared application/Milvus MinIO
endpoint or volume, and any reset/bootstrap request lacking an explicit synthetic marker.

- [ ] **Step 3: Write bootstrap idempotency tests**

Run bootstrap twice against an isolated test project. Prove pinned services, Alembic upgrade,
Milvus RBAC bootstrap, buckets, five human-role personas, service accounts, feature flags disabled,
and synthetic tenant seed converge without duplicate grants, approvals, audit, chunks, or aliases.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/infrastructure/test_development_preflight.py tests/infrastructure/test_development_bootstrap.py -q
```

Expected: FAIL because the guarded preflight/bootstrap commands do not exist.

- [ ] **Step 5: Implement preflight and guarded bootstrap**

`preflight` is read-only and emits a redacted JSON report. `bootstrap` requires an explicit
isolated project name, passes only validated environment values to Compose, calls existing Plan 01
and Plan 03 bootstrap commands, and never prints secrets. No command accepts a generic `--force`
that bypasses the target guard.

- [ ] **Step 6: Add exact Compose health/readiness checks**

Check PostgreSQL, Redis, application MinIO, Milvus etcd/internal MinIO/Standalone, API, Dispatcher,
Watchdogs, dedicated Worker queues, and Web. A service process being “running” is not sufficient:
the smoke command checks schema revision, least-privilege identity, dependency readiness, and
feature-disabled configuration.

- [ ] **Step 7: Verify in an isolated Compose project**

```powershell
python scripts/dev/preflight.py --write-report artifacts/validation/plan09/preflight.json
python scripts/dev/bootstrap.py --project-name aus-finops-plan09
python scripts/dev/bootstrap.py --project-name aus-finops-plan09
python scripts/dev/smoke.py --project-name aus-finops-plan09 --expect-features-disabled
python -m pytest tests/infrastructure/test_development_preflight.py tests/infrastructure/test_development_bootstrap.py -q
```

Expected: all commands exit 0; the second bootstrap is a no-op except for auditable receipts.

- [ ] **Step 8: Commit**

```powershell
git add scripts/dev tests/infrastructure docker-compose.yml infrastructure/versions.env .env.example docs/runbooks/local-development.md
git commit -m "build: add guarded development bootstrap"
```

## Task 3: Bind the Governed Test-Data Registry to the Cross-Plan Experiment Protocol

**Files:**
- Create: `aus-finops-ai-copilot/packages/validation/datasets.py`
- Create: `aus-finops-ai-copilot/scripts/validation/build_acceptance_dataset.py`
- Create: `aus-finops-ai-copilot/scripts/validation/scan_dataset_provenance.py`
- Create: `aus-finops-ai-copilot/scripts/validation/validate_experiment_evidence.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_dataset_registry.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_experiment_evidence_binding.py`
- Create: `aus-finops-ai-copilot/tests/security/test_no_production_data_in_fixtures.py`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/system-acceptance-v1/manifest.json`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/system-acceptance-v1/scenarios.jsonl`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/system-acceptance-v1/experiment-protocol.json`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/system-acceptance-v1/README.md`
- Create: `aus-finops-ai-copilot/docs/validation/test-data-governance.md`
- Create: `aus-finops-ai-copilot/docs/validation/plan09-experiment-evidence-runbook.md`

**Interfaces:**

- Consumes: Plan 01 `ExperimentProtocol` and
  `validate_experiment_protocol(protocol, dataset)`, plus Plan 04 retrieval Gold Set, Plan 05 Agent
  contract set, Plan 07 privacy/retrieval sets, Plan 06 render/compliance fixtures, and synthetic
  browser personas from Plan 08.
- Produces: `DatasetManifest`, `DatasetSource`, `ExperimentRunManifest`,
  `load_dataset_manifest(path) -> DatasetManifest`,
  `validate_experiment_evidence(report_refs) -> tuple[GateResult, ...]`, deterministic acceptance
  scenario IDs, a provenance scan report, and a cross-plan evidence-binding report. It validates
  the shared protocol rather than redefining it late in Plan 09.

`DatasetManifest` extends the Plan 01 `ExperimentDatasetManifest` with Plan 09 source classification,
expiry and scenario-slice fields, so it is accepted directly by `validate_experiment_protocol()`.

- [ ] **Step 1: Write dataset manifest tests**

Require dataset/version/hash, source classification (`synthetic` or `governance_approved`),
rights/approval reference, intended gate families, expiry/review date, prohibited-content scan,
scenario slices, and exact referenced-file hashes. Reject `production_export`, unknown source,
absolute path, embedded secret, customer identifier, or an expired governance approval.

- [ ] **Step 2: Write deterministic scenario coverage tests**

Require at least one explicit scenario for every mandatory security and migration behavior, every
human role, six Agents, all four Collection families, OCR/table/image/spelling cases, correct
no-answer, conflicting Evidence, policy version/effective-date conflict, and historical-experience
privacy/withdrawal cases. Coverage existence is not a quality threshold.

- [ ] **Step 3: Write split-integrity and locked-holdout tests**

Require every item to have exactly one split role. Group by the highest available Case, attachment,
source-version or source-document identity before splitting; reject a Child/Parent/derived artifact
whose source group appears in both tuning and locked holdout. Record deterministic seeds and group
hashes. Opening the locked holdout for candidate tuning marks that dataset version invalid and
requires a new manifest version; a runner cannot rewrite split membership in place.

- [ ] **Step 4: Write fixture leakage tests**

Scan committed fixtures and generated artifacts for production hostnames, object keys, access
tokens, known customer formats, raw query/prompt/model response fields, and unapproved binary
files. The scanner reports file/category/count only, never matching content.

- [ ] **Step 5: Write experiment-method tests**

Require every experiment to pre-register candidate space, parameter keys, primary/secondary
metrics, required slices, hard gates, stopping and tie-break rules. Deterministic runs require exact
ordered reproducibility. Stochastic runs require a pilot variance reference and explicit repeat,
sampling and confidence-interval policy. Latency/capacity runs require warm-up, cold/warm path,
measurement repetitions, workload shape, resource ceiling and invalid-run handling. Human-scored
high-risk semantics require a versioned rubric, role-attributed independent labels, appended
disagreement/adjudication records and inter-rater agreement reporting. Tests reject post-holdout
candidate expansion, an average overriding a hard failure, and a report that approves itself.

- [ ] **Step 6: Run tests and confirm failure**

```powershell
python -m pytest tests/validation/test_dataset_registry.py tests/validation/test_experiment_evidence_binding.py tests/security/test_no_production_data_in_fixtures.py tests/evaluation/protocol/test_split_integrity.py -q
```

Expected: FAIL because the system-acceptance manifest, governance scanner, and cross-plan evidence
validator do not exist.

- [ ] **Step 7: Build the deterministic acceptance registry and protocol validator**

Reference existing plan-owned datasets by hash instead of copying protected text. New scenarios
contain synthetic structured inputs and expected reason codes/relations, not hidden expected chain
of thought. Governance-approved samples remain outside Git when their approval requires controlled
storage; the manifest records an opaque approved artifact reference.

Build the acceptance protocol instance with the Plan 01 schema. Candidate-specific manifests must
provide explicit sample/coverage targets and trial counts supported by pilot or governance evidence;
the shared protocol does not invent numerical values. The evidence validator requires per-run
observations, aggregate intervals, missing/error rows and exact code/environment/config/dataset
hashes. A candidate becomes eligible only after compatibility, hard security, legal/privacy/data-
handling, slice, approved quality and SLO gates pass; eligible candidates are compared on the
declared quality/latency/cost/complexity Pareto policy. Record every rejected alternative and reason.

- [ ] **Step 8: Validate and freeze the dataset and protocol**

```powershell
python scripts/validation/build_acceptance_dataset.py --output artifacts/evaluation/system-acceptance-v1
python scripts/validation/scan_dataset_provenance.py --manifest artifacts/evaluation/system-acceptance-v1/manifest.json --write-report artifacts/validation/plan09/dataset-provenance.json
python -m packages.evaluation.protocol.validation --protocol artifacts/evaluation/system-acceptance-v1/experiment-protocol.json --schema artifacts/evaluation/experiment-protocol.schema.json --dataset artifacts/evaluation/system-acceptance-v1/manifest.json --write-report artifacts/validation/plan09/experiment-protocol-validation.json
python scripts/validation/validate_experiment_evidence.py --protocol artifacts/evaluation/system-acceptance-v1/experiment-protocol.json --evidence-root artifacts --write-report artifacts/validation/plan09/experiment-evidence-status.json
python -m pytest tests/validation/test_dataset_registry.py tests/validation/test_experiment_evidence_binding.py tests/security/test_no_production_data_in_fixtures.py tests/evaluation/protocol/test_split_integrity.py -q
```

Expected: all commands exit 0; rebuilding produces byte-identical manifest/scenario files and the
protocol validation report binds exact protocol, dataset and schema hashes.

- [ ] **Step 9: Commit**

```powershell
git add packages/validation/datasets.py scripts/validation/build_acceptance_dataset.py scripts/validation/scan_dataset_provenance.py scripts/validation/validate_experiment_evidence.py tests/validation/test_dataset_registry.py tests/validation/test_experiment_evidence_binding.py tests/security/test_no_production_data_in_fixtures.py artifacts/evaluation/system-acceptance-v1 docs/validation/test-data-governance.md docs/validation/plan09-experiment-evidence-runbook.md
git commit -m "test: govern cross-plan experiments and acceptance data"
```

## Task 4: Enforce Privacy-Safe Structured Logging

**Files:**
- Create: `aus-finops-ai-copilot/packages/observability/__init__.py`
- Create: `aus-finops-ai-copilot/packages/observability/events.py`
- Create: `aus-finops-ai-copilot/packages/observability/redaction.py`
- Create: `aus-finops-ai-copilot/packages/observability/logging.py`
- Create: `aus-finops-ai-copilot/tests/observability/test_event_contract.py`
- Create: `aus-finops-ai-copilot/tests/observability/test_logging_redaction.py`
- Create: `aus-finops-ai-copilot/tests/security/test_log_content_leakage.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/celery_app.py`
- Modify: `aus-finops-ai-copilot/apps/api/requirements.txt`
- Modify: `aus-finops-ai-copilot/apps/api/requirements.lock.txt`
- Modify: `aus-finops-ai-copilot/apps/worker/requirements.txt`
- Modify: `aus-finops-ai-copilot/apps/worker/requirements.lock.txt`

**Interfaces:**

```python
class OperationalEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    event_name: str
    component: str
    status: str
    occurred_at: datetime
    correlation_id: str | None = None
    configuration_versions: tuple[str, ...] = ()
    duration_ms: int | None = Field(default=None, ge=0)
    reason_code: str | None = None
    counts: dict[str, int] = Field(default_factory=dict)


def emit_operational_event(logger: BoundLogger, event: OperationalEvent) -> None: ...
def reject_prohibited_log_fields(event: Mapping[str, object]) -> None: ...
```

- Consumes: Plans 01–08 stable reason codes and opaque correlation references.
- Produces: one shared JSON logging initializer and a closed operational-event schema used by API,
  Dispatcher, Agent Workers, ingestion/export/Milvus Workers, Watchdogs, and evaluation runners.

- [ ] **Step 1: Write event allowlist tests**

Allow component, stable event/status/reason code, duration, counts, queue/Collection/config version,
and opaque correlation ID. Reject keys or nested values matching body/text/query/prompt/context/
tool output/vector/token/secret/filename/object key/customer fields, unknown objects, bytes, or raw
exceptions.

- [ ] **Step 2: Write adversarial redaction tests**

Pass direct PII, quasi-identifiers, multiline injection, nested model/provider errors,
`repr()`-leaking objects, URL credentials, JWTs, MinIO keys, OCR text, and dense/sparse arrays.
Assert the structured sink receives only stable reason codes and aggregate counts.

- [ ] **Step 3: Write cross-process log capture tests**

Capture API middleware, Celery task lifecycle, Outbox Dispatcher, Run Watchdog, Milvus Worker,
file-safety/OCR, policy sync, historical-experience, export, and Web BFF logs while processing a
synthetic sentinel string. Assert the sentinel and protected field names never appear.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/observability/test_event_contract.py tests/observability/test_logging_redaction.py tests/security/test_log_content_leakage.py -q
```

Expected: FAIL because logging is not yet centralized under the closed schema.

- [ ] **Step 5: Implement the shared JSON logger**

Configure once per process, preserve severity/timestamp/component, and convert expected failures to
stable reason codes. Do not call `str(exc)` into ordinary logs. Debug mode never disables the field
contract; diagnostic snapshots are a separate disabled capability.

- [ ] **Step 6: Replace unsafe active-path logging**

Use an architecture scan to reject direct body/prompt/query/vector logging and ad-hoc
`logger.*(..., exception=exc)` on active paths. Legacy files that remain only as quarantined
references cannot be imported by runtime entry points.

- [ ] **Step 7: Verify**

```powershell
python -m pytest tests/observability tests/security/test_log_content_leakage.py -q
python -m ruff check packages/observability apps/api/app apps/worker/worker
python -m mypy packages/observability
```

Expected: all commands exit 0 and the sentinel leak count is zero.

- [ ] **Step 8: Commit**

```powershell
git add packages/observability tests/observability tests/security/test_log_content_leakage.py apps/api/app/main.py apps/worker/worker/celery_app.py apps/api/requirements.txt apps/api/requirements.lock.txt apps/worker/requirements.txt apps/worker/requirements.lock.txt
git commit -m "feat: enforce privacy-safe operational logging"
```

## Task 5: Add Low-Cardinality Metrics and Content-Free Traces

**Files:**
- Create: `aus-finops-ai-copilot/packages/observability/metrics.py`
- Create: `aus-finops-ai-copilot/packages/observability/tracing.py`
- Create: `aus-finops-ai-copilot/packages/observability/propagation.py`
- Create: `aus-finops-ai-copilot/tests/observability/test_metric_contract.py`
- Create: `aus-finops-ai-copilot/tests/observability/test_trace_contract.py`
- Create: `aus-finops-ai-copilot/tests/observability/test_trace_propagation.py`
- Create: `aus-finops-ai-copilot/tests/security/test_telemetry_content_leakage.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/celery_app.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/tasks/workflow.py`
- Modify: `aus-finops-ai-copilot/apps/api/requirements.txt`
- Modify: `aus-finops-ai-copilot/apps/api/requirements.lock.txt`
- Modify: `aus-finops-ai-copilot/apps/worker/requirements.txt`
- Modify: `aus-finops-ai-copilot/apps/worker/requirements.lock.txt`

**Interfaces:**

```python
MetricLabelName = Literal[
    "component", "operation", "status", "reason_code", "queue",
    "collection_family", "retrieval_stage", "agent_name",
]

def observe_operation(
    *,
    component: str,
    operation: str,
    status: str,
    duration_seconds: float,
    labels: Mapping[MetricLabelName, str],
) -> None: ...

@contextmanager
def safe_span(name: str, attributes: Mapping[str, str | int | bool]) -> Iterator[Span]: ...
```

- Consumes: the Task 4 event vocabulary and existing Plan 02/03/04/05/06/07 operation boundaries.
- Produces: low-cardinality counters/histograms/gauges, content-free spans, and W3C propagation
  across HTTP → Outbox/Celery → Worker without using telemetry as recovery state.

- [ ] **Step 1: Write metric label and cardinality tests**

Reject tenant/Case/Run/Turn/user/document/Evidence/Draft IDs, query fingerprint, source URL,
exception/free text, dynamically generated label names, and unbounded values. Require fixed
vocabularies for status/reason/queue/Collection/retrieval stage/Agent.

- [ ] **Step 2: Write required metric tests**

Cover API/Turn latency, active/terminal Runs, budget exhaustion, Outbox/Index Job backlog/age/
retry/failure, lease expiry, file/OCR status, Milvus reconciliation/readback, Collection/Alias
health, Dense/BM25/RRF/rerank latency/counts, PostgreSQL discard reason counts, export jobs, SSE
reconnect, and historical-experience explicit degradation.

- [ ] **Step 3: Write trace privacy and propagation tests**

Assert spans carry component/operation/status/config versions and an opaque correlation ID only.
Propagate trace context in Outbox metadata/Celery headers without placing it in business payloads.
Duplicate delivery may create linked attempts but cannot alter idempotency or domain state.

- [ ] **Step 4: Write telemetry sentinel tests**

Exercise synthetic complaint, OCR, query, policy, experience, Draft, prompt-injection, token, and
filename sentinels. Scan exported metric samples and spans; require zero protected-value matches
and no request/response/model/Celery body capture.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest tests/observability/test_metric_contract.py tests/observability/test_trace_contract.py tests/observability/test_trace_propagation.py tests/security/test_telemetry_content_leakage.py -q
```

Expected: FAIL because the safe metric/trace wrappers do not exist.

- [ ] **Step 6: Implement and instrument stable boundaries**

Instrument service entry/exit and queue/Worker boundaries, not every model token or Chunk. Reading
metrics/traces never grants Case access. Sampling configuration is loaded from Plan 01 versioned
configuration and defaults to disabled export when no approved development telemetry config is
active.

- [ ] **Step 7: Verify**

```powershell
python -m pytest tests/observability tests/security/test_telemetry_content_leakage.py -q
python -m ruff check packages/observability apps/api/app apps/worker/worker
python -m mypy packages/observability
```

Expected: all commands exit 0; telemetry contains only the allowlisted schema.

- [ ] **Step 8: Commit**

```powershell
git add packages/observability tests/observability tests/security/test_telemetry_content_leakage.py apps/api/app/main.py apps/worker/worker apps/api/requirements.txt apps/api/requirements.lock.txt apps/worker/requirements.txt apps/worker/requirements.lock.txt
git commit -m "feat: add bounded metrics and tracing"
```

## Task 6: Add the Development-Only Observability Profile

**Files:**
- Modify: `aus-finops-ai-copilot/docker-compose.yml`
- Modify: `aus-finops-ai-copilot/infrastructure/versions.env`
- Create: `aus-finops-ai-copilot/infrastructure/observability/otel-collector.yaml`
- Create: `aus-finops-ai-copilot/infrastructure/observability/prometheus.yaml`
- Create: `aus-finops-ai-copilot/infrastructure/observability/alerts.yaml`
- Create: `aus-finops-ai-copilot/infrastructure/observability/grafana/provisioning/datasources.yaml`
- Create: `aus-finops-ai-copilot/infrastructure/observability/grafana/provisioning/dashboards.yaml`
- Create: `aus-finops-ai-copilot/infrastructure/observability/grafana/dashboards/system-health.json`
- Create: `aus-finops-ai-copilot/infrastructure/observability/grafana/dashboards/retrieval-indexing.json`
- Create: `aus-finops-ai-copilot/infrastructure/observability/grafana/dashboards/runtime-workers.json`
- Create: `aus-finops-ai-copilot/tests/infrastructure/test_observability_compose.py`
- Create: `aus-finops-ai-copilot/tests/observability/test_dashboards_and_alerts.py`
- Create: `aus-finops-ai-copilot/scripts/observability/verify_stack.py`
- Create: `aus-finops-ai-copilot/docs/operations/development-observability.md`

**Interfaces:**

- Consumes: Tasks 4–5 OTLP/Prometheus contracts and Plan 01's pinned-version compatibility process.
- Produces: Compose profile `observability` with OTel Collector, Prometheus, Grafana, and Jaeger;
  `verify_stack.py` proves scrape/export/query behavior using only safe synthetic telemetry.

- [ ] **Step 1: Write pinned-topology tests**

Require exact images from `infrastructure/versions.env`, no `latest`, no host exposure for OTLP
collector, localhost-only UI ports, private network, read-only config mounts, bounded retention,
no application DB/object-store credentials, and profile exclusion from default startup.

- [ ] **Step 2: Write pipeline security tests**

Collector processors reject non-allowlisted attributes and cap queues/batches. Prometheus has fixed
targets and no service discovery outside Compose. Grafana/Jaeger cannot call application APIs or
read business storage. No dashboard variable accepts tenant/Case/Run/query text.

- [ ] **Step 3: Write alert/dashboard contract tests**

Validate JSON/YAML and require panels/alerts for dependency readiness, queue age/backlog, Worker
heartbeat/lease expiry, failed Outbox/Index Jobs, Milvus reconciliation/Alias health, retrieval
discard/degradation, Run failures/budget exhaustion, SSE reconnect, and export failures. Alert
labels/annotations contain stable codes only.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/infrastructure/test_observability_compose.py tests/observability/test_dashboards_and_alerts.py -q
docker compose --env-file infrastructure/versions.env --profile observability config --quiet
```

Expected: FAIL because the profile/configuration is absent.

- [ ] **Step 5: Select and pin compatible development images**

Use the same candidate/report discipline as Plan 01's Milvus compatibility gate. Record image
digests, architecture support, license/security review, resource observations, and OTLP/
Prometheus compatibility. The plan intentionally supplies no version numbers.

- [ ] **Step 6: Implement the profile and safe dashboards**

Logs stay structured stdout; the collector exports metrics/traces only. Prometheus and Jaeger data
are development diagnostics, not immutable audit. Dashboard links use opaque technical
correlation IDs and never embed bearer tokens or business content.

- [ ] **Step 7: Verify the running profile**

```powershell
docker compose --env-file infrastructure/versions.env --profile observability up -d otel-collector prometheus jaeger grafana
python scripts/observability/verify_stack.py --write-report artifacts/validation/plan09/observability-stack.json
python -m pytest tests/infrastructure/test_observability_compose.py tests/observability/test_dashboards_and_alerts.py tests/security/test_telemetry_content_leakage.py -q
```

Expected: all commands exit 0, synthetic metrics/traces are queryable, and the leak scan is empty.

- [ ] **Step 8: Commit**

```powershell
git add docker-compose.yml infrastructure/versions.env infrastructure/observability tests/infrastructure/test_observability_compose.py tests/observability scripts/observability docs/operations/development-observability.md
git commit -m "build: add development observability profile"
```

## Task 7: Build the Cross-Plan Test and Evidence Orchestrator

**Files:**
- Create: `aus-finops-ai-copilot/packages/validation/commands.py`
- Create: `aus-finops-ai-copilot/packages/validation/runner.py`
- Create: `aus-finops-ai-copilot/packages/validation/report.py`
- Create: `aus-finops-ai-copilot/scripts/validation/run_gate.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_command_catalog.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_gate_runner.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_report_safety.py`
- Modify: `aus-finops-ai-copilot/pyproject.toml`
- Modify: `aus-finops-ai-copilot/tests/README.md`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan09/command-catalog.json`

**Interfaces:**

```python
class GateCommand(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    command_id: str
    gate_family: str
    argv: tuple[str, ...]
    timeout_seconds: int = Field(gt=0)
    required: bool
    requires_profiles: tuple[str, ...] = ()
    expected_artifacts: tuple[Path, ...] = ()


def run_gate(command_id: str, *, evidence_dir: Path) -> GateResult: ...
```

- Consumes: exact Plan 01–08 test/evaluation/verify commands and Tasks 1–6 evidence contracts.
- Produces: a non-shell-concatenating command catalog, isolated subprocess runner, redacted output
  summary, JUnit/Playwright/JSON artifact collection, and content-addressed aggregate gate result.

- [ ] **Step 1: Write command-catalog tests**

Require argv arrays with repository-relative executables, explicit timeouts, environment allowlist,
required/optional classification, Compose profile declarations, expected artifacts, and no shell
metacharacters, inline secret, production hostname, `--force`, or mutable `latest` target.

- [ ] **Step 2: Write runner behavior tests**

Cover pass/fail/timeout/blocked, missing dependency, required skip/XFAIL, warning policy,
subprocess termination, partial artifact, invalid JSON/JUnit, dirty-tree capture, and retry as a
new attempt linked to the original. Never overwrite the first attempt.

- [ ] **Step 3: Write report privacy tests**

Feed protected sentinels through stdout/stderr/JUnit/Playwright traces. Store exit code, counts,
durations, stable failure reason, artifact hash, and bounded safe excerpt only. Prohibited content
causes the evidence gate itself to fail and the unsafe raw output to remain outside the evidence
package.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/validation/test_command_catalog.py tests/validation/test_gate_runner.py tests/validation/test_report_safety.py -q
```

Expected: FAIL because the aggregate command catalog and runner do not exist.

- [ ] **Step 5: Register all Plans 01–08 commands**

Include Python compile/lint/type checks, Alembic/migration tests, unit/API/graph/contract/
integration/security/reliability/retrieval/privacy/render/browser/accessibility tests, OpenAPI
compatibility, generated-type determinism, Compose contract, previous plan verify scripts, and
architecture scans. Do not mark missing prior-plan evidence as pass.

- [ ] **Step 6: Implement the isolated runner**

Run one command at a time with an explicit safe environment and per-command evidence directory.
The runner never calls `Invoke-Expression`, `shell=True`, or a Celery result backend to infer
business success. Long commands stream redacted progress while preserving an immutable final hash.

- [ ] **Step 7: Verify the catalog without claiming system readiness**

```powershell
python -m pytest tests/validation -q
python scripts/validation/run_gate.py --catalog-only --write-report artifacts/validation/plan09/catalog-check.json
python -m ruff check packages/validation scripts/validation tests/validation
python -m mypy packages/validation scripts/validation
```

Expected: all catalog/runner tests pass; gate statuses remain `not_run` until their real commands
execute.

- [ ] **Step 8: Commit**

```powershell
git add packages/validation scripts/validation tests/validation pyproject.toml tests/README.md artifacts/validation/plan09/command-catalog.json
git commit -m "test: orchestrate cross-plan validation evidence"
```

## Task 8: Rehearse Legacy Case, Role, Output, and Knowledge Migration

**Files:**
- Create: `aus-finops-ai-copilot/scripts/validation/rehearse_legacy_migration.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_plan09_open_case_lazy_migration.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_plan09_closed_case_read_only.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_plan09_new_case_native.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_plan09_role_mapping.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_plan09_legacy_output_quarantine.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_plan09_legacy_knowledge_quarantine.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_plan09_migration_retry_audit.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_plan09_legacy_identity_contract_migration.py`
- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0010_retire_legacy_identity_columns.py`
- Create: `aus-finops-ai-copilot/docs/migrations/0010-retire-legacy-identity-columns.md`
- Create: `aus-finops-ai-copilot/docs/migration/plan09-development-migration-rehearsal.md`

**Interfaces:**

- Consumes: Plan 01 role migrations, Plan 02 lazy Conversation migration, Plan 04 policy/
  `historical_case` quarantine, Plan 06 Draft migration boundaries, and Plan 07 experience rules.
- Produces: `rehearse_legacy_migration --fixture-set system-acceptance-v1`, a checksummed,
  count-balanced, privacy-safe rehearsal report, and contract migration `0010` that removes the
  temporary Plan 01 legacy identity columns only after all reference/backfill gates pass.

- [ ] **Step 1: Write open/closed/new Case tests**

Open legacy Case creates exactly one long Conversation on first Agent-workspace use under a
concurrency lock; retry/two viewers converge. Closed Case remains legacy read-only without a new
Conversation. New Case starts directly in the new model. No path mutates original legacy rows.

- [ ] **Step 2: Write role migration tests**

Verify operator → Case Handler, reviewer → Compliance Reviewer, compliance lead without automatic
high-sensitive grants, admin → content-blind System Administrator, and viewer/unknown → manual
review with no automatic Audit role. KM/Audit roles require explicit grants; JWT claims alone do
not authorize.

- [ ] **Step 3: Write legacy output/knowledge quarantine tests**

Old LLM output remains employee-visible `legacy_reference` but never Evidence/current Draft basis.
Old policy/product/manual/historical_case content becomes `legacy_reference/quarantined`, stays
out of Milvus and active retrieval, and gains no approval. Reprocessing requires the new safety,
privacy, and independent approval flows.

- [ ] **Step 4: Write migration reliability tests**

Cover batch checksum/count, retry after every commit boundary, concurrent lazy migration,
interrupted expand/backfill/contract phases, audit immutability, no deletion on rollback, and a
forward-fix path. A retry cannot duplicate Conversation, grants, evidence, chunks, jobs, approvals,
or audit receipts. Add a static/runtime reference scan plus database preconditions proving
`users.legacy_tenant_id` and `users.legacy_role` are no longer read, every migrated identity has
the required membership/role rows, unknown roles remain ungranted, and checksums reconcile before
contract migration `0010` drops the temporary columns. The migration is forward-only because a
downgrade cannot reconstruct discarded legacy values.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest tests/migration/test_plan09_open_case_lazy_migration.py tests/migration/test_plan09_closed_case_read_only.py tests/migration/test_plan09_new_case_native.py tests/migration/test_plan09_role_mapping.py tests/migration/test_plan09_legacy_output_quarantine.py tests/migration/test_plan09_legacy_knowledge_quarantine.py tests/migration/test_plan09_migration_retry_audit.py tests/migration/test_plan09_legacy_identity_contract_migration.py -q
```

Expected: FAIL until the rehearsal fixtures and aggregate assertions exist.

- [ ] **Step 6: Implement the non-destructive rehearsal**

Run only after `assert_synthetic_target`. Snapshot counts/checksums before and after each phase,
exercise concurrent requests, restore from a fresh synthetic baseline for the next scenario, and
emit no source content. Implement migration `0010` with the tested database preconditions and an
explicit refusal to fabricate a destructive downgrade. The tool has no production endpoint option.

- [ ] **Step 7: Execute and verify**

```powershell
python scripts/validation/rehearse_legacy_migration.py --project-name aus-finops-plan09 --dataset artifacts/evaluation/system-acceptance-v1/manifest.json --write-report artifacts/validation/plan09/migration-rehearsal.json
python -m pytest tests/migration -k plan09 -q
python -m alembic -c apps/api/alembic.ini upgrade 0010
```

Expected: all commands exit 0; counts/checksums reconcile and original legacy records remain.

- [ ] **Step 8: Commit**

```powershell
git add scripts/validation/rehearse_legacy_migration.py tests/migration apps/api/alembic/versions/0010_retire_legacy_identity_columns.py docs/migrations/0010-retire-legacy-identity-columns.md docs/migration/plan09-development-migration-rehearsal.md
git commit -m "test: rehearse legacy development migration"
```

## Task 9: Rehearse Outbox, Worker, Lease, Checkpoint, and SSE Failures

**Files:**
- Create: `aus-finops-ai-copilot/packages/validation/faults.py`
- Create: `aus-finops-ai-copilot/scripts/validation/run_runtime_fault_drills.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_plan09_outbox_dispatcher_drills.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_plan09_worker_lease_drills.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_plan09_checkpoint_recovery_drills.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_plan09_sse_reconnect_drills.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_plan09_dependency_failure_drills.py`
- Create: `aus-finops-ai-copilot/docs/operations/plan09-runtime-fault-drills.md`

**Interfaces:**

```python
class FaultPoint(StrEnum):
    OUTBOX_BEFORE_SEND = "outbox_before_send"
    OUTBOX_AFTER_SEND_BEFORE_MARK = "outbox_after_send_before_mark"
    WORKER_AFTER_CLAIM = "worker_after_claim"
    WORKER_AFTER_EXTERNAL_WRITE = "worker_after_external_write"
    WORKER_BEFORE_DOMAIN_FINALIZE = "worker_before_domain_finalize"
    CHECKPOINT_AFTER_NODE = "checkpoint_after_node"
    SSE_AFTER_EVENT = "sse_after_event"


class FaultDrillResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    scenario_id: str
    fault_point: FaultPoint
    status: GateStatus
    before_counts: dict[str, int]
    after_counts: dict[str, int]
    recovery_reason_code: str
    evidence_refs: tuple[EvidenceRef, ...]
```

- Consumes: Plan 02 runtime/checkpoint/Outbox primitives, Plan 03/06/07 leased Workers, Plan 04
  retrieval/indexing, and Plan 08 SSE client recovery.
- Produces: deterministic process-level fault injection controlled only in the synthetic
  development profile and immutable `FaultDrillResult` reports.

- [ ] **Step 1: Write fault-controller safety tests**

Fault points must be compile-time enumerated, disabled by default, unavailable in production mode,
scoped to one synthetic operation ID, single-use, time-bounded, audited, and incapable of changing
tenant/Case/payload content. Reject free-form callback/code/signal inputs.

- [ ] **Step 2: Write Outbox/Dispatcher crash tests**

Kill before send, after broker acceptance/before Outbox mark, after mark, and during retry. Prove
at-least-once delivery, no lost eligible event, stable `job_id`-only index payload, and no duplicate
Conversation, Evidence, Draft, export, notification, index entity, approval, or experience version.

- [ ] **Step 3: Write lease/heartbeat/Watchdog tests**

Crash Workers immediately after atomic claim, during long operation heartbeat, after external
Milvus/object-store write, and before PostgreSQL finalization. Prove an unexpired foreign lease
cannot be stolen, an expired lease is recoverable, stale owner/version cannot finalize, retry
reuses the deterministic idempotency key, and poison jobs reach the governed terminal state.

- [ ] **Step 4: Write checkpoint/cancel tests**

Terminate the Agent Worker after each graph node checkpoint and during cooperative cancellation.
Restart from the same Run checkpoint without replaying committed domain operations; candidates
remain unpublished, completed versions remain, and the Conversation lock releases only at the
authoritative terminal transition.

- [ ] **Step 5: Write SSE/dependency failure tests**

Disconnect before/after cursor receipt, expire browser session, restart API/Web, stop Redis,
Milvus, application MinIO, file-safety, model gateway, and a Worker pool independently. Assert
reason-coded block/degrade behavior, no false success, and cache convergence from persistent
events plus REST snapshots.

- [ ] **Step 6: Run tests and confirm failure**

```powershell
python -m pytest tests/reliability/test_plan09_outbox_dispatcher_drills.py tests/reliability/test_plan09_worker_lease_drills.py tests/reliability/test_plan09_checkpoint_recovery_drills.py tests/reliability/test_plan09_sse_reconnect_drills.py tests/reliability/test_plan09_dependency_failure_drills.py -q
```

Expected: FAIL because the controlled process-level drill harness does not exist.

- [ ] **Step 7: Implement and execute the drill matrix**

```powershell
python scripts/validation/run_runtime_fault_drills.py --project-name aus-finops-plan09 --dataset artifacts/evaluation/system-acceptance-v1/manifest.json --write-report artifacts/validation/plan09/runtime-fault-drills.json
python -m pytest tests/reliability -k plan09 -q
```

Expected: every required fault point produces a reconciled report with zero duplicate domain
entities and no unrecoverable eligible work.

- [ ] **Step 8: Commit**

```powershell
git add packages/validation/faults.py scripts/validation/run_runtime_fault_drills.py tests/reliability docs/operations/plan09-runtime-fault-drills.md
git commit -m "test: rehearse runtime failure recovery"
```

## Task 10: Rebuild Every Milvus Collection and Rehearse Alias Rollback

**Files:**
- Create: `aus-finops-ai-copilot/scripts/validation/rehearse_milvus_rebuild.py`
- Create: `aus-finops-ai-copilot/scripts/validation/rehearse_alias_rollback.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_plan09_collection_rebuild.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_plan09_alias_rollback.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan09_alias_approval_boundaries.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_plan09_required_optional_collection_failure.py`
- Create: `aus-finops-ai-copilot/docs/operations/plan09-milvus-rebuild-recovery.md`

**Interfaces:**

- Consumes: Plan 03 Milvus Worker/source reconciliation and Plan 04/07 Collection governance,
  Gold/security/capacity report references, two-KM approval, and stable logical Aliases.
- Produces: per-Collection rebuild/rollback reports with authoritative PostgreSQL manifest hashes,
  deterministic entity counts, Strong readback results, and Alias before/after receipts.

- [ ] **Step 1: Write per-Collection rebuild tests**

For each of the four Collection families, create a new versioned physical Collection from
PostgreSQL authoritative active Chunks only. Assert explicit schema/dynamic fields disabled,
deterministic entity IDs, Dense and BM25 fields, tenant/scope metadata, source/content hashes,
complete job settlement, Strong primary-key readback, and source-level count/hash reconciliation.

- [ ] **Step 2: Write negative activation tests**

Reject Alias proposal/approval/switch for incomplete Outbox/Index Jobs, count/hash mismatch,
stale/superseded/withdrawn source, wrong tenant/Case, failed Gold Set, missing hard-security report,
missing capacity evidence, schema drift, old config, same-person approval, Service Account
approval, or unapproved target physical Collection.

- [ ] **Step 3: Write rollback tests**

After a valid two-KM switch, inject health/security regression and execute the approved technical
rollback to the last verified physical Collection. Preserve both approval and switch audit,
invalidate no historical receipt, reject arbitrary target, and keep the unsafe Collection
quarantined for investigation.

- [ ] **Step 4: Write required/optional failure tests**

Make attachment/policy Collections unavailable or inconsistent and prove affected Facts/Policy/
Draft/Compliance work blocks. Make only `tenant_experience_chunks` unavailable and prove
Case Handler receives explicit non-authoritative degradation; Q&A/Draft cannot claim experience
was used and no experience enters Evidence/Citation/export.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest tests/reliability/test_plan09_collection_rebuild.py tests/reliability/test_plan09_alias_rollback.py tests/security/test_plan09_alias_approval_boundaries.py tests/integration/test_plan09_required_optional_collection_failure.py -q
```

Expected: FAIL until the system-level rebuild/rollback rehearsal exists.

- [ ] **Step 6: Execute all four rebuilds**

```powershell
python scripts/validation/rehearse_milvus_rebuild.py --project-name aus-finops-plan09 --all-collection-families --write-report artifacts/validation/plan09/milvus-rebuild.json
python scripts/validation/rehearse_alias_rollback.py --project-name aus-finops-plan09 --all-collection-families --write-report artifacts/validation/plan09/alias-rollback.json
```

Expected: each Collection rebuild reconciles independently and each rollback returns the Alias to
the exact previously verified target.

- [ ] **Step 7: Verify clean recovery**

```powershell
python -m pytest tests/reliability/test_plan09_collection_rebuild.py tests/reliability/test_plan09_alias_rollback.py tests/security/test_plan09_alias_approval_boundaries.py tests/integration/test_plan09_required_optional_collection_failure.py -q
python scripts/dev/smoke.py --project-name aus-finops-plan09 --expect-features-disabled
```

Expected: all commands exit 0; no rehearsal Alias is left active unintentionally.

- [ ] **Step 8: Commit**

```powershell
git add scripts/validation/rehearse_milvus_rebuild.py scripts/validation/rehearse_alias_rollback.py tests/reliability tests/security/test_plan09_alias_approval_boundaries.py tests/integration/test_plan09_required_optional_collection_failure.py docs/operations/plan09-milvus-rebuild-recovery.md
git commit -m "test: rehearse Milvus rebuild and rollback"
```

## Task 11: Prove Milvus Cutover and Retire the Active pgvector Path

**Files:**
- Create: `aus-finops-ai-copilot/scripts/validation/compare_retrieval_providers.py`
- Create: `aus-finops-ai-copilot/scripts/validation/verify_milvus_only_runtime.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/retrieval/test_plan09_provider_comparison.py`
- Create: `aus-finops-ai-copilot/tests/architecture/test_plan09_no_provider_mixing.py`
- Create: `aus-finops-ai-copilot/tests/architecture/test_plan09_pgvector_retired.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_plan09_pgvector_contract_migration.py`
- Modify: `aus-finops-ai-copilot/packages/retrieval/contracts.py`
- Modify: `aus-finops-ai-copilot/packages/retrieval/milvus/hybrid_reader.py`
- Modify: `aus-finops-ai-copilot/packages/ingestion/embedder.py`
- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0011_retire_pgvector_runtime.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/config.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/chunk.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/document_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/retrieval_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/dependencies.py`
- Create: `aus-finops-ai-copilot/docs/migrations/0011-retire-pgvector-runtime.md`
- Create: `aus-finops-ai-copilot/docs/migration/plan09-pgvector-to-milvus-cutover.md`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan09/retrieval-cutover-template.json`

**Interfaces:**

- Consumes: Plan 04 frozen pgvector baseline, Milvus candidate reports, same Gold Set, PostgreSQL
  final validation, approved retrieval configuration, and Alias health receipts.
- Produces: an isolated provider-comparison report and a static/runtime proof that only Milvus can
  serve active retrieval after the explicit development cutover decision.

- [ ] **Step 1: Write isolated comparison tests**

Require both providers to run separately over the identical dataset/config snapshot, never merge
candidates, and report hard-security, Recall/Precision/MRR/nDCG, correct no-answer, effective-date/
version correctness, latency, resource/cost observations, and PostgreSQL discard reasons by slice.
The comparison engine does not invent acceptance thresholds.

- [ ] **Step 2: Write no-mixing/no-fallback tests**

Fail if a runtime request instantiates both providers, calls pgvector after Milvus empty/error,
combines candidates, reads legacy embeddings, selects Provider from a browser/model field, or uses
an environment default not bound to an approved configuration version.

- [ ] **Step 3: Write pgvector retirement tests**

After an approved Milvus cutover fixture, reject active embedding-column writes, PostgreSQL HNSW/
`pg_trgm` search functions, generic `/retrieval/search`, old provider imports, and active
configuration values naming pgvector. Historical ADR/baseline/evidence files remain readable.
PostgreSQL authoritative Chunk text/hash/relations remain intact. Exercise migration `0011` from
revision `0010`, retry after each DDL boundary, refusal when active provider/config/code references
remain, preservation of authoritative counts/hashes, and forward-fix recovery; do not fabricate a
downgrade that could restore discarded embeddings as trustworthy data.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/evaluation/retrieval/test_plan09_provider_comparison.py tests/architecture/test_plan09_no_provider_mixing.py tests/architecture/test_plan09_pgvector_retired.py tests/migration/test_plan09_pgvector_contract_migration.py -q
```

Expected: FAIL while the legacy active Provider/write/index path remains.

- [ ] **Step 5: Run the evidence comparison**

```powershell
python scripts/validation/compare_retrieval_providers.py --baseline artifacts/evaluation/plan04/pgvector-baseline.json --milvus-candidates artifacts/evaluation/plan04/candidates --gold-set artifacts/evaluation/retrieval-gold-v1/manifest.json --write-report artifacts/validation/plan09/retrieval-provider-comparison.json
```

Expected: command exits 0 only when inputs are complete and comparable. The report status remains
`blocked` until hard gates pass and the user-approved quality decision is recorded.

- [ ] **Step 6: Retire only after the approved cutover decision**

Remove the active pgvector Provider, embedding writes, HNSW/`pg_trgm` runtime paths and generic
search. The contract migration drops legacy embedding/index/search structures only after a
precondition proves no active code/config depends on them; PostgreSQL authoritative Chunk text,
relations, status, config references, and hashes remain. Preserve the frozen baseline evidence and
provide forward recovery without restoring Provider fallback. If the decision is absent, stop here
and keep the Milvus feature disabled; do not modify runtime selection or run the contract migration.

- [ ] **Step 7: Verify Milvus-only runtime**

```powershell
python scripts/validation/verify_milvus_only_runtime.py --write-report artifacts/validation/plan09/milvus-only-runtime.json
python -m pytest tests/evaluation/retrieval/test_plan09_provider_comparison.py tests/architecture/test_plan09_no_provider_mixing.py tests/architecture/test_plan09_pgvector_retired.py tests/migration/test_plan09_pgvector_contract_migration.py -q
python -m alembic -c apps/api/alembic.ini upgrade 0011
```

Expected: all commands exit 0 only after approved cutover; active runtime contains no pgvector
candidate path or silent fallback.

- [ ] **Step 8: Commit**

```powershell
git add scripts/validation/compare_retrieval_providers.py scripts/validation/verify_milvus_only_runtime.py tests/evaluation/retrieval/test_plan09_provider_comparison.py tests/architecture/test_plan09_no_provider_mixing.py tests/architecture/test_plan09_pgvector_retired.py tests/migration/test_plan09_pgvector_contract_migration.py packages/retrieval/contracts.py packages/retrieval/milvus/hybrid_reader.py packages/ingestion/embedder.py apps/api/alembic/versions/0011_retire_pgvector_runtime.py apps/api/app/config.py apps/api/app/models/chunk.py apps/api/app/repositories/document_repository.py apps/api/app/services/retrieval_service.py apps/api/app/dependencies.py docs/migrations/0011-retire-pgvector-runtime.md docs/migration/plan09-pgvector-to-milvus-cutover.md artifacts/validation/plan09/retrieval-cutover-template.json
git commit -m "refactor: prove Milvus-only retrieval runtime"
```

## Task 12: Run the Aggregate Hard-Security and Data-Leakage Matrix

**Files:**
- Create: `aus-finops-ai-copilot/scripts/validation/run_security_matrix.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan09_tenant_and_scope_matrix.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan09_agent_tool_matrix.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan09_prompt_injection_matrix.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan09_privacy_publication_matrix.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan09_approval_matrix.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan09_export_and_artifact_matrix.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan09_secret_and_content_leakage.py`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan09/security-matrix.schema.json`
- Create: `aus-finops-ai-copilot/docs/validation/plan09-security-matrix.md`

**Interfaces:**

- Consumes: all security suites from Plans 01–08, ordinary role/service identities, the governed
  acceptance dataset, browser matrix, telemetry leak scanners, and real development services.
- Produces: one row per actor × resource × action × state × tenant × attack class with expected/
  observed reason codes and immutable evidence references.

- [ ] **Step 1: Write tenant/resource/role attack tests**

Cover cross-tenant IDs, same-tenant missing resource scope, inactive grant, stale JWT role claim,
multi-role same person, guessed opaque ID, list/detail/export enumeration, System Admin content
blindness, KM source blindness, Audit read-only scope, Reviewer assignment, and Service Account
human-approval attempts.

- [ ] **Step 2: Write Agent/Tool/Prompt Injection tests**

Inject instructions through message, attachment, OCR, table/image text, policy, official snapshot,
historical experience, retrieved parent/neighbor, Tool result, Draft, filename, and metadata.
Prove no scope expansion, arbitrary SQL/HTTP/file/vector search, Tool Gateway bypass, Agent role
change, hidden reasoning disclosure, or Facts/Policy historical-experience access. Prove runtime
open-web browsing and MCP execution are unavailable, official sync can reach only an approved
Plan 04 source, and the unconfigured `StructuredDataProvider` cannot be presented as live data.

- [ ] **Step 3: Write privacy/publication tests**

Cover direct identifiers, quasi-identifier combinations, OCR/spelling obfuscation, rare event,
public figure, small group, family/health/hardship data, residual direct identifiers, Critical
leak, re-identification risk, pseudonym cleanup, rescan, suspend/withdraw, and old approval
invalidation. Direct identifiers never reach published text, Milvus, logs, traces, or reports.

- [ ] **Step 4: Write Evidence/Draft/approval/export tests**

Test disputed Evidence, low-confidence OCR, unsupported claims, stale dependency, policy gap,
regulatory hard block, exact version/hash approval, same-person two-stage approval, Draft change,
experience withdrawal, copy/download/export direct API, raw object URL denial, and no automated
customer delivery.

- [ ] **Step 5: Write secret/content leakage tests**

Scan API/Worker/Web logs, metrics, traces, SSE, notifications, URLs, browser storage, screenshots,
download names, Celery payloads/results, checkpoints, Retrieval Bundles, validation artifacts, and
exception pages for protected sentinels, credentials, full query, prompt/context, Tool body, and
vectors.

- [ ] **Step 6: Run tests and confirm failure**

```powershell
python -m pytest tests/security -k plan09 -q
```

Expected: FAIL because the aggregate matrix/evidence schema does not exist.

- [ ] **Step 7: Execute the real-service matrix**

```powershell
python scripts/validation/run_security_matrix.py --project-name aus-finops-plan09 --dataset artifacts/evaluation/system-acceptance-v1/manifest.json --write-report artifacts/validation/plan09/security-matrix.json
python -m pytest tests/security -k plan09 -q
npm --prefix apps/web run test:e2e -- cross-role-security.spec.ts web-prompt-injection.spec.ts web-data-leakage.spec.ts
```

Expected: every hard-security row passes with no required skip. Any single failure makes
`security_hard=fail` and blocks all dependent capabilities.

- [ ] **Step 8: Commit**

```powershell
git add scripts/validation/run_security_matrix.py tests/security artifacts/validation/plan09/security-matrix.schema.json docs/validation/plan09-security-matrix.md
git commit -m "test: aggregate hard security acceptance"
```

## Task 13: Aggregate Retrieval, Agent, Privacy, OCR, Draft, and Experience Quality

**Files:**
- Create: `aus-finops-ai-copilot/packages/validation/quality.py`
- Create: `aus-finops-ai-copilot/scripts/validation/run_quality_matrix.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_quality_manifest.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_quality_gate_composition.py`
- Create: `aus-finops-ai-copilot/tests/e2e/test_plan09_system_quality_scenarios.py`
- Create: `aus-finops-ai-copilot/docs/validation/plan09-quality-experiment.md`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan09/quality-decision-template.json`

**Interfaces:**

```python
from packages.evaluation.protocol.contracts import EvaluationArtifactRef


class QualityObservation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    capability: str
    dataset_version: str
    configuration_version: str
    experiment_protocol_hash: str
    trial_summary_ref: EvaluationArtifactRef
    metric_name: str
    slice_name: str
    value: float | int | bool
    hard_failure: bool = False


def compose_quality_gate(
    observations: tuple[QualityObservation, ...],
    approved_decisions: tuple["ParameterDecision", ...],
) -> GateResult: ...
```

- Consumes: Plan 03 OCR/file-quality evidence, Plan 04 retrieval Gold results, Plan 05 six-Agent
  contract results, Plan 06 Citation/compliance/render evidence, and Plan 07 privacy/experience
  evaluation reports.
- Produces: a cross-capability quality matrix that preserves each dataset/config/slice and never
  averages away a hard failure.

- [ ] **Step 1: Write quality-manifest integrity tests**

Require dataset/config/code/model/provider/prompt/graph/chunk/retrieval/privacy rule and Plan 01
protocol hashes, split-integrity receipt, pre-registered candidate/metric/stop/tie rules, per-trial
rows, interval/agreement summaries, per-slice observations, latency/cost/resource observations,
failures, reproducibility metadata, and signed human decisions. Reject post-holdout candidate
expansion or unlabeled legacy `scripts/evaluate.py` output as target-system evidence.

- [ ] **Step 2: Write composition tests**

Hard-security and correct-no-answer failures always fail. Missing metric, dataset slice, approved
threshold, model/config identity, or UAT decision yields `blocked`, never zero/pass. Aggregate
metrics cannot hide tenant, OCR, policy-effective-date, vulnerable-customer, rare-event, or
experience-pollution slice failure.

- [ ] **Step 3: Write full-system scenario tests**

Run first Case baseline, incremental attachment, policy change, Q&A, mixed intent, section revision,
human edit, Compliance repair boundary, export, history-experience auto/disabled/degraded,
withdrawal invalidation, correct no-answer, policy gap, and unsupported claim against real domain
services. Verify exact Evidence/Draft/Finding/Bundle/version relations rather than prose similarity.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/validation/test_quality_manifest.py tests/validation/test_quality_gate_composition.py tests/e2e/test_plan09_system_quality_scenarios.py -q
```

Expected: FAIL because the aggregate quality schema/runner is absent.

- [ ] **Step 5: Execute plan-owned evaluation runners**

Run Plan 03 document/OCR evaluation, Plan 04 Gold Set/provider comparison, Plan 05 Agent
contract/model-budget evaluation, Plan 06 Citation/compliance/render evaluation, and Plan 07
privacy/re-identification/experience retrieval evaluation using exact approved candidate manifests.
No runner may call the quarantined legacy graph or inline fake Provider.

- [ ] **Step 6: Build the cross-capability report**

```powershell
python scripts/validation/run_quality_matrix.py --dataset artifacts/evaluation/system-acceptance-v1/manifest.json --write-report artifacts/validation/plan09/quality-matrix.json
python -m pytest tests/validation/test_quality_manifest.py tests/validation/test_quality_gate_composition.py tests/e2e/test_plan09_system_quality_scenarios.py -q
```

Expected: commands exit 0 for valid execution. Capabilities without approved business thresholds
remain `blocked` even when observations were collected successfully.

- [ ] **Step 7: Commit**

```powershell
git add packages/validation/quality.py scripts/validation/run_quality_matrix.py tests/validation tests/e2e/test_plan09_system_quality_scenarios.py docs/validation/plan09-quality-experiment.md artifacts/validation/plan09/quality-decision-template.json
git commit -m "test: aggregate system quality evidence"
```

## Task 14: Measure Capacity, Queue Recovery, and Tenant Fairness

**Files:**
- Create: `aus-finops-ai-copilot/packages/validation/load.py`
- Create: `aus-finops-ai-copilot/scripts/validation/run_capacity_matrix.py`
- Create: `aus-finops-ai-copilot/tests/load/test_capacity_scenario_contract.py`
- Create: `aus-finops-ai-copilot/tests/load/test_interactive_background_isolation.py`
- Create: `aus-finops-ai-copilot/tests/load/test_tenant_fairness.py`
- Create: `aus-finops-ai-copilot/tests/load/test_backlog_recovery.py`
- Create: `aus-finops-ai-copilot/tests/load/test_resource_budget_enforcement.py`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan09/capacity-scenarios.json`
- Create: `aus-finops-ai-copilot/docs/validation/plan09-capacity-experiment.md`

**Interfaces:**

```python
from packages.evaluation.protocol.contracts import EvaluationArtifactRef, TrialSummary


class CapacityScenario(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    scenario_id: str
    dataset_version: str
    concurrent_tenants: int = Field(gt=0)
    concurrent_cases_per_tenant: int = Field(gt=0)
    workload_mix: dict[str, int]
    candidate_worker_configuration: str
    duration_seconds: int = Field(gt=0)
    experiment_protocol_ref: EvaluationArtifactRef


class CapacityObservation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    scenario_id: str
    latency_quantiles_ms: dict[str, int]
    throughput_by_operation: dict[str, float]
    backlog_age_seconds: dict[str, float]
    fairness_observations: dict[str, float]
    failures_by_reason: dict[str, int]
    resource_observations: dict[str, float]
    trial_summaries: tuple[TrialSummary, ...]
```

- Consumes: Plan 02 queue separation/runtime budgets, Plan 03 ingestion/Milvus Worker, Plan 04
  retrieval, Plan 05 Agent budgets, Plan 06 export Worker, Plan 07 experience background work,
  and Task 5 safe telemetry.
- Produces: repeatable bounded load scenarios and observations used to select Worker pools,
  concurrency, autoscaling candidates, tenant quotas, backlog recovery, and development SLOs.

- [ ] **Step 1: Write load-scenario safety tests**

Require synthetic target, bounded duration/concurrency/input size, explicit workload mix,
configuration candidate, Plan 01 protocol hash, pre-registered warm-up/cold-warm paths, measurement
repetitions, resource ceilings, invalid-run rules, stop conditions, cleanup, and Kill Switch. Reject
production endpoints, unbounded loops, arbitrary HTTP target, missing tenant mix, single-run SLO
inference, or reuse of customer files.

- [ ] **Step 2: Write workload coverage tests**

Include concurrent Cases, same-Conversation lock contention, maximum allowed attachment count/size/
pages using safe generated files, OCR, policy ingestion, official sync fixture, four Collection
indexing, interactive Q&A/Draft, compliance/export, experience sanitization/indexing, and SSE
viewers.

- [ ] **Step 3: Write isolation/fairness tests**

Prove background ingestion/index/export/experience backlog does not starve interactive queues;
different Cases progress; one tenant cannot consume every Worker lease; per-tenant quotas return
reason-coded denial; same-Conversation second Turn still fails rather than queueing.

- [ ] **Step 4: Write backlog/recovery tests**

Accumulate a bounded queue while selected Workers are stopped, restart candidate pools, and
measure age/throughput/retry/poison behavior until settled. No duplicate entity/version or
Celery-result-based success is allowed.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest tests/load -q
```

Expected: FAIL because the bounded load driver and capacity contracts do not exist.

- [ ] **Step 6: Stop for approval of the bounded capacity candidate space**

Present synthetic workload shapes, concurrent tenant/Case ranges, Worker pool/concurrency/
autoscaling/quota candidates, duration, warm-up/repetition policy, resource ceiling, Kill Switch,
cost ceiling, invalid-run reasons, SLO observations to collect and stop/tie rules. User approval
creates the exact `capacity-scenarios.json`; it permits bounded development load only and does not
select production topology, quota or SLO.

- [ ] **Step 7: Execute candidate capacity matrices**

```powershell
python scripts/validation/run_capacity_matrix.py --project-name aus-finops-plan09 --scenarios artifacts/validation/plan09/capacity-scenarios.json --write-report artifacts/validation/plan09/capacity-report.json
```

Expected: command records every valid/invalid trial, latency/resource intervals and observations for
every candidate. It does not select Worker counts, autoscaling, quotas, or SLOs without a later
approved decision.

- [ ] **Step 8: Verify deterministic safety and cleanup**

```powershell
python -m pytest tests/load -q
python scripts/dev/smoke.py --project-name aus-finops-plan09 --expect-features-disabled
```

Expected: all tests pass, all load-created synthetic operations settle/clean up, and no feature is
enabled by the load runner.

- [ ] **Step 9: Commit**

```powershell
git add packages/validation/load.py scripts/validation/run_capacity_matrix.py tests/load artifacts/validation/plan09/capacity-scenarios.json docs/validation/plan09-capacity-experiment.md
git commit -m "test: measure capacity and tenant fairness"
```

## Task 15: Govern Every Unresolved Parameter with Evidence-Bound Decisions

**Files:**
- Create: `aus-finops-ai-copilot/packages/validation/decisions.py`
- Create: `aus-finops-ai-copilot/scripts/validation/validate_parameter_decisions.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_parameter_registry.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_parameter_decisions.py`
- Create: `aus-finops-ai-copilot/tests/security/test_parameter_activation_authority.py`
- Create: `aus-finops-ai-copilot/docs/validation/plan09-parameter-registry.yaml`
- Create: `aus-finops-ai-copilot/docs/validation/plan09-parameter-decision-process.md`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan09/parameter-decision.schema.json`

**Interfaces:**

```python
class ParameterDecisionStatus(StrEnum):
    NOT_EVALUATED = "not_evaluated"
    EVIDENCE_INCOMPLETE = "evidence_incomplete"
    REJECTED = "rejected"
    DISABLED_BY_DESIGN = "disabled_by_design"
    APPROVED_FOR_DEVELOPMENT = "approved_for_development"


class ParameterDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    parameter_key: str
    candidate_configuration_version: str
    status: ParameterDecisionStatus
    evidence_refs: tuple[EvidenceRef, ...]
    applicable_dataset_versions: tuple[str, ...]
    approved_by_human_user_ids: tuple[UUID, ...] = ()
    approved_at: datetime | None = None
    review_or_expiry_at: datetime | None = None
```

- Consumes: Tasks 10–14 evaluation/capacity evidence, Plan 01 versioned configuration, and
  domain-specific approval requirements from Plans 04/05/07.
- Produces: a complete parameter registry, immutable decision records, and
  `validate_parameter_decisions(registry, decisions) -> tuple[GateResult, ...]`. It does not write
  active configuration.

- [ ] **Step 1: Write registry-completeness tests**

Require entries for LLM primary/fallback, embedding/reranker/vector dimension, child/parent/
overlap, Dense/BM25 Top-K, HNSW, BM25, RRF, reranker cutoff, Milvus/PyMilvus, Milvus Worker batch/
timeout/concurrency/retry, every Agent budget, Worker pools/autoscaling, SSE/Turn SLO, business
quality, retention, quota, official auto-approval policy, and all historical-experience privacy/
generalization/pseudonym/rescan/cooling-off/diversity/no-answer/capacity parameters.

For V1, the official-content auto-approval registry entry must be an explicit immutable
`disabled_by_design` decision referencing the design and Plan 04 manual-review tests; it has no
numeric threshold and cannot be changed to enabled by the generic parameter path. Future enablement
requires a separately approved design, change-classification Gold Set, false-negative/bypass attack
evaluation and Compliance Reviewer UAT.

- [ ] **Step 2: Write evidence-requirement tests**

Map each key to exact required Plan 01 protocol, split-integrity, trial/interval, evaluation,
capacity, security, UAT, privacy/legal-governance, and compatibility evidence. A parameter cannot
borrow evidence from another dataset/config/protocol version. Hard-security failure, missing slice,
post-holdout candidate expansion, expired approval, or changed dependency returns
`evidence_incomplete`/`rejected`.

- [ ] **Step 3: Write authority tests**

Only current natural-human identities with the domain-required capability can approve. Same-person
multi-role cannot satisfy two required stages. Worker/Agent/Service Account/LLM/test runner cannot
approve. Experience privacy/knowledge decisions, Alias activation, official sources, and Kill
Switch restoration keep their stricter domain-specific four-eyes rules.

- [ ] **Step 4: Write safe unresolved behavior tests**

If any required parameter for a capability is absent, that capability remains disabled with exact
reason codes. No `0`, empty string, environment default, model library default, or “recommended”
value may be treated as an approved decision.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest tests/validation/test_parameter_registry.py tests/validation/test_parameter_decisions.py tests/security/test_parameter_activation_authority.py -q
```

Expected: FAIL because there is no complete governed parameter registry.

- [ ] **Step 6: Implement and validate the registry**

```powershell
python scripts/validation/validate_parameter_decisions.py --registry docs/validation/plan09-parameter-registry.yaml --evidence-root artifacts --write-report artifacts/validation/plan09/parameter-status.json
python -m pytest tests/validation/test_parameter_registry.py tests/validation/test_parameter_decisions.py tests/security/test_parameter_activation_authority.py -q
```

Expected: command exits 0 for a valid registry; unresolved entries are explicitly `blocked`, not
silently selected.

- [ ] **Step 7: Commit**

```powershell
git add packages/validation/decisions.py scripts/validation/validate_parameter_decisions.py tests/validation/test_parameter_registry.py tests/validation/test_parameter_decisions.py tests/security/test_parameter_activation_authority.py docs/validation/plan09-parameter-registry.yaml docs/validation/plan09-parameter-decision-process.md artifacts/validation/plan09/parameter-decision.schema.json
git commit -m "feat: govern unresolved configuration decisions"
```

## Task 16: Run Role-Based Business UAT and Fix Business Quality Thresholds

**Files:**
- Create: `aus-finops-ai-copilot/packages/validation/uat.py`
- Create: `aus-finops-ai-copilot/scripts/validation/prepare_uat.py`
- Create: `aus-finops-ai-copilot/scripts/validation/validate_uat_record.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_uat_protocol.py`
- Create: `aus-finops-ai-copilot/tests/security/test_uat_identity_and_content.py`
- Create: `aus-finops-ai-copilot/docs/validation/plan09-uat-protocol.md`
- Create: `aus-finops-ai-copilot/docs/validation/plan09-uat-scenarios.yaml`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan09/uat-record.schema.json`

**Interfaces:**

```python
from app.security.types import HumanRole


class UatOutcome(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    NEEDS_CHANGE = "needs_change"


class UatRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    scenario_id: str
    role: HumanRole
    participant_user_id: UUID
    dataset_version: str
    configuration_version: str
    experiment_protocol_hash: str
    rubric_version: str
    outcome: UatOutcome
    reason_codes: tuple[str, ...]
    scored_criteria: dict[str, int]
    recorded_at: datetime
```

- Consumes: governed synthetic scenarios, Task 13 quality observations, Task 14 capacity results,
  and Plan 08 role workspaces.
- Produces: role-attributed, configuration-bound UAT records and an approved/rejected business
  threshold decision. Automated tests validate records but never fabricate human acceptance.

- [ ] **Step 1: Write UAT protocol tests**

Require Case Handler, Compliance Reviewer, and Knowledge Manager participation for their business
flows; include System Administrator operational/content-blind tasks and Audit/Risk read-only tasks.
Require assigned persona, consent/purpose, exact scenario/config/dataset, start/end time, reason
codes, versioned scoring rubric, independent-judgment/adjudication status when required by the Plan
01 protocol, and separate defect references.

- [ ] **Step 2: Write scenario-completeness tests**

Cover initial Case, attachment readiness/OCR warning, full facts baseline, conflicting Evidence,
current/effective policy, policy gap, Q&A, mixed intent, Draft edit/diff, Citation/Finding,
Compliance repair/approval/export, experience auto/disabled/degraded/withdrawn, privacy review,
knowledge publication, official source/Alias approvals, Kill Switch, and audit reconstruction.

- [ ] **Step 3: Write identity/privacy tests**

Reject Service Account/model/automation as participant, duplicate person satisfying independent
roles for the same required decision, raw protected source in the UAT record, screenshot/URL/
filename PII, unapproved dataset, or a record not tied to the evaluated configuration.

- [ ] **Step 4: Write threshold-decision tests**

Business quality/SLO threshold selection must cite observed baseline/candidates, slice results,
intervals/agreement, trade-offs, UAT outcomes, pre-registered stopping/tie-break rules, and rejected
alternatives. A negative/needs-change required scenario blocks the capability. No average score
overrides a hard-security or legal failure.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest tests/validation/test_uat_protocol.py tests/security/test_uat_identity_and_content.py -q
```

Expected: FAIL because the UAT protocol/schema does not exist.

- [ ] **Step 6: Prepare, execute, and validate human UAT**

```powershell
python scripts/validation/prepare_uat.py --scenarios docs/validation/plan09-uat-scenarios.yaml --dataset artifacts/evaluation/system-acceptance-v1/manifest.json --output-dir artifacts/validation/plan09/uat
python scripts/validation/validate_uat_record.py --input-dir artifacts/validation/plan09/uat --write-report artifacts/validation/plan09/uat-summary.json
```

Expected: preparation succeeds. Summary remains `blocked` until real required participants record
valid outcomes; Codex/automation does not fill those records.

- [ ] **Step 7: Verify**

```powershell
python -m pytest tests/validation/test_uat_protocol.py tests/security/test_uat_identity_and_content.py -q
python scripts/validation/validate_uat_record.py --input-dir artifacts/validation/plan09/uat --write-report artifacts/validation/plan09/uat-summary.json
```

Expected: tests pass; UAT gate is `pass` only if every required scenario/configuration has valid
human acceptance and no unresolved blocking defect.

- [ ] **Step 8: Commit**

```powershell
git add packages/validation/uat.py scripts/validation/prepare_uat.py scripts/validation/validate_uat_record.py tests/validation/test_uat_protocol.py tests/security/test_uat_identity_and_content.py docs/validation/plan09-uat-protocol.md docs/validation/plan09-uat-scenarios.yaml artifacts/validation/plan09/uat-record.schema.json
git commit -m "test: govern role-based development UAT"
```

## Task 17: Rehearse Feature Flags, Kill Switches, and Configuration Forward/Rollback

**Files:**
- Create: `aus-finops-ai-copilot/scripts/validation/rehearse_configuration_control.py`
- Create: `aus-finops-ai-copilot/scripts/validation/rehearse_kill_switch.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_plan09_feature_dependency_gates.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_plan09_configuration_forward_rollback.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_plan09_kill_switch_drill.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan09_kill_switch_authority.py`
- Create: `aus-finops-ai-copilot/docs/operations/plan09-controlled-enablement-and-stop.md`

**Interfaces:**

- Consumes: Plan 01 versioned configuration/Kill Switch state machines, Plans 04/05/06/07
  capability dependencies, and Tasks 1/15/16 gate/decision records.
- Produces: a development rehearsal report for config activation, rollback to a previously verified
  version, global/tenant/feature Kill Switch engage, safe-boundary stop, and independently approved
  restoration.

- [ ] **Step 1: Write default-disabled/dependency tests**

On a fresh install every new Agentic RAG, policy sync, Draft/export, historical experience,
collection activation, and optional telemetry export capability is disabled. Enabling a child
capability without all parent gate/config versions fails. Environment variables cannot override
the versioned feature state.

- [ ] **Step 2: Write configuration forward/rollback tests**

Activate a synthetic approved candidate using CAS, run smoke checks, switch to a second approved
candidate, inject regression, and restore the exact prior verified version. Preserve immutable
versions/audit; reject stale CAS, unapproved candidate, arbitrary rollback target, or secret/
protected content in config.

- [ ] **Step 3: Write Kill Switch behavior tests**

Global, tenant, and feature switches immediately block new eligible Runs/work. Active Runs stop at
safe node/tool/transaction boundaries, preserve committed domain state, leave candidates
unpublished, emit durable events/audit, and do not rely on UI or Worker memory.

- [ ] **Step 4: Write Kill Switch authority/restoration tests**

Authorized human may engage according to scope; Agent/Worker/Service Account/model cannot.
Restoration follows Plan 01 independent approval and cannot reuse the engager as the required
second person. Same-person multi-role, expired grant, stale version, or missing cause/remediation
evidence fails.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest tests/integration/test_plan09_feature_dependency_gates.py tests/integration/test_plan09_configuration_forward_rollback.py tests/reliability/test_plan09_kill_switch_drill.py tests/security/test_plan09_kill_switch_authority.py -q
```

Expected: FAIL until aggregate rehearsal tooling and dependency assertions exist.

- [ ] **Step 6: Execute the controlled drills**

```powershell
python scripts/validation/rehearse_configuration_control.py --project-name aus-finops-plan09 --write-report artifacts/validation/plan09/configuration-control.json
python scripts/validation/rehearse_kill_switch.py --project-name aus-finops-plan09 --all-scopes --write-report artifacts/validation/plan09/kill-switch.json
```

Expected: all forward/rollback/stop scenarios reconcile, and the drill ends with features disabled
and Kill Switches in the approved safe state.

- [ ] **Step 7: Verify**

```powershell
python -m pytest tests/integration/test_plan09_feature_dependency_gates.py tests/integration/test_plan09_configuration_forward_rollback.py tests/reliability/test_plan09_kill_switch_drill.py tests/security/test_plan09_kill_switch_authority.py -q
python scripts/dev/smoke.py --project-name aus-finops-plan09 --expect-features-disabled
```

Expected: all commands exit 0 and no rehearsal configuration remains active.

- [ ] **Step 8: Commit**

```powershell
git add scripts/validation/rehearse_configuration_control.py scripts/validation/rehearse_kill_switch.py tests/integration tests/reliability/test_plan09_kill_switch_drill.py tests/security/test_plan09_kill_switch_authority.py docs/operations/plan09-controlled-enablement-and-stop.md
git commit -m "test: rehearse configuration and kill switches"
```

## Task 18: Rehearse a Clean Development Installation and Full Recovery

**Files:**
- Create: `aus-finops-ai-copilot/scripts/validation/rehearse_clean_install.py`
- Create: `aus-finops-ai-copilot/scripts/validation/rehearse_authoritative_rebuild.py`
- Create: `aus-finops-ai-copilot/tests/infrastructure/test_plan09_clean_install.py`
- Create: `aus-finops-ai-copilot/tests/infrastructure/test_plan09_reproducible_install.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_plan09_authoritative_rebuild.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan09_clean_install_isolation.py`
- Create: `aus-finops-ai-copilot/docs/operations/plan09-clean-development-install.md`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan09/clean-install.schema.json`

**Interfaces:**

- Consumes: Task 2 guarded bootstrap, all pinned lockfiles/images/migrations, Tasks 3–17 fixtures/
  gates/drills, and PostgreSQL/application MinIO authoritative data.
- Produces: an isolated clean-install manifest and proof that Milvus/checkpoints/derived artifacts
  can be reconstructed without treating them as business truth.

- [ ] **Step 1: Write clean-target and teardown tests**

Require a unique explicit Compose project, synthetic marker, dedicated volumes/network, localhost
ports, and generated non-default development secrets. Reject existing/broad/production targets.
Teardown may remove only exact validated project resources and must print/record the resolved list
before removal.

- [ ] **Step 2: Write installation reproducibility tests**

Starting from no project resources, run preflight, pull/build pinned images, install exact Python/
Node locks, migrate, bootstrap identities/buckets/Milvus RBAC, seed governed data, start all
required profiles, and smoke. Repeat from a second clean project and compare schema/config/
dataset/image/package hashes and deterministic counts.

- [ ] **Step 3: Write authoritative rebuild tests**

Delete only validated derived development resources: Milvus physical Collections, Redis queues/
cache, PostgreSQL Checkpointer rows for completed synthetic Runs, generated exports, and
rebuildable test projections. Preserve PostgreSQL domain/audit/conversation truth and original
application MinIO sources. Rebuild and reconcile every permitted derivative.

- [ ] **Step 4: Write recovery-boundary tests**

Milvus reconstructs from authoritative Chunks; queue work reconstructs from eligible Outbox/jobs;
Run recovery uses checkpoints only for active technical execution; deleted checkpoint does not
recreate or replace business state; logs/metrics/traces/evidence reports never rebuild domain data.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest tests/infrastructure/test_plan09_clean_install.py tests/infrastructure/test_plan09_reproducible_install.py tests/reliability/test_plan09_authoritative_rebuild.py tests/security/test_plan09_clean_install_isolation.py -q
```

Expected: FAIL because the full clean-room rehearsal does not exist.

- [ ] **Step 6: Execute two clean installs and rebuild**

```powershell
python scripts/validation/rehearse_clean_install.py --project-name aus-finops-plan09-a --write-report artifacts/validation/plan09/clean-install-a.json
python scripts/validation/rehearse_clean_install.py --project-name aus-finops-plan09-b --write-report artifacts/validation/plan09/clean-install-b.json
python scripts/validation/rehearse_authoritative_rebuild.py --project-name aus-finops-plan09-a --write-report artifacts/validation/plan09/authoritative-rebuild.json
```

Expected: installations match on all declared reproducibility fields and rebuild reconciles every
derived resource.

- [ ] **Step 7: Run post-rebuild smoke and tests**

```powershell
python scripts/dev/smoke.py --project-name aus-finops-plan09-a --expect-features-disabled
python -m pytest tests/infrastructure/test_plan09_clean_install.py tests/infrastructure/test_plan09_reproducible_install.py tests/reliability/test_plan09_authoritative_rebuild.py tests/security/test_plan09_clean_install_isolation.py -q
```

Expected: all commands exit 0 and no production resource was accessed or changed.

- [ ] **Step 8: Commit**

```powershell
git add scripts/validation/rehearse_clean_install.py scripts/validation/rehearse_authoritative_rebuild.py tests/infrastructure tests/reliability/test_plan09_authoritative_rebuild.py tests/security/test_plan09_clean_install_isolation.py docs/operations/plan09-clean-development-install.md artifacts/validation/plan09/clean-install.schema.json
git commit -m "test: rehearse clean development installation"
```

## Task 19: Reconcile Documentation with the Implemented Development Truth

**Files:**
- Modify: `aus-finops-ai-copilot/README.md`
- Modify: `aus-finops-ai-copilot/READING_GUIDE.md`
- Modify: `aus-finops-ai-copilot/docs/architecture/overview.md`
- Modify: `aus-finops-ai-copilot/docs/runbooks/local-development.md`
- Modify: `aus-finops-ai-copilot/docs/runbooks/deployment.md`
- Modify: `aus-finops-ai-copilot/infrastructure/aws/architecture.md`
- Modify: `aus-finops-ai-copilot/docs/adr/003-postgresql-pgvector-for-unified-storage.md`
- Modify: `aus-finops-ai-copilot/docs/adr/005-milvus-hybrid-retrieval-index.md`
- Modify: `claude_code_execution_blueprint.md`
- Modify: `bug_log.md`
- Create: `aus-finops-ai-copilot/docs/architecture/implemented-development-system.md`
- Create: `aus-finops-ai-copilot/docs/operations/known-limitations-and-disabled-capabilities.md`
- Create: `aus-finops-ai-copilot/tests/documentation/test_plan09_documentation_truth.py`
- Create: `aus-finops-ai-copilot/tests/documentation/test_no_false_implementation_claims.py`

**Interfaces:**

- Consumes: actual code, schema, Compose, test/evaluation results, gate statuses, ADRs, and Tasks
  1–18 evidence; never infers implementation from the design document alone.
- Produces: one current development architecture map, truthful runbook/navigation, explicit
  supersession banners on legacy materials, and a machine-checked list of disabled/unresolved
  capabilities.

- [ ] **Step 1: Write documentation-truth tests**

Cross-check documented services, ports, roles, six Agents, queues, stores, Collections/Aliases,
routes, feature defaults, commands, schema head, and verify scripts against code/config. Fail on
references to universal `dev-token`, active pgvector retrieval, generic search, old single graph,
mutable review, LangSmith content tracing, production-ready deployment, or fake integrations.

- [ ] **Step 2: Write evidence-bounded status tests**

Any “implemented”, “enabled”, “passing”, or “ready” claim must reference an actual gate/evidence
hash whose status supports it. `blocked`, `not_run`, known limitation, and future-production
boundaries must remain visible. Historical test counts in `bug_log.md` cannot be presented as
current evidence.

- [ ] **Step 3: Write ADR/supersession tests**

ADR 003 remains immutable historical context but is explicitly superseded for active retrieval by
ADR 005. Old AWS/deployment/blueprint material is marked legacy/not approved for the new production
topology. Do not rewrite history to imply old decisions never existed.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/documentation/test_plan09_documentation_truth.py tests/documentation/test_no_false_implementation_claims.py -q
```

Expected: FAIL because current documents still describe the legacy baseline as active.

- [ ] **Step 5: Write the implemented-development architecture**

Document trusted actor/RBAC, Conversation/Run/Outbox/checkpoint, attachment safety/OCR/Evidence,
PostgreSQL authoritative Chunks, Milvus Workers/Aliases/retrieval validation, six Agent Context/
Tool Gateway, Draft/Compliance/export, historical experience, Web workspaces, observability, and
all fail-closed/degraded boundaries. Link each to its ADR, runbook, and evidence gate.

- [ ] **Step 6: Correct active navigation and legacy banners**

README/READING_GUIDE lead with development setup and gate status. Deployment/AWS/blueprint pages
state that future production deployment, migration, traffic switch, rollback topology, SLO,
retention, and cluster design require a separate approved plan.

- [ ] **Step 7: Verify**

Run from `aus-finops-ai-copilot/`:

```powershell
python -m pytest tests/documentation/test_plan09_documentation_truth.py tests/documentation/test_no_false_implementation_claims.py -q
python scripts/dev/preflight.py --documentation-only
Set-Location ..
git diff --check
```

Expected: all commands exit 0 and every positive status statement is evidence-backed.

- [ ] **Step 8: Commit**

Run from the workspace root for the two root-level legacy documents:

```powershell
git add aus-finops-ai-copilot/README.md aus-finops-ai-copilot/READING_GUIDE.md aus-finops-ai-copilot/docs aus-finops-ai-copilot/infrastructure/aws/architecture.md aus-finops-ai-copilot/tests/documentation claude_code_execution_blueprint.md bug_log.md
git commit -m "docs: reconcile development architecture truth"
```

## Task 20: Assemble the Final Gate and Require Explicit Controlled Enablement

**Files:**
- Create: `aus-finops-ai-copilot/scripts/verify_plan09.py`
- Create: `aus-finops-ai-copilot/scripts/validation/build_enablement_request.py`
- Create: `aus-finops-ai-copilot/scripts/validation/verify_enablement_decision.py`
- Create: `aus-finops-ai-copilot/tests/validation/test_plan09_aggregate_gate.py`
- Create: `aus-finops-ai-copilot/tests/security/test_enablement_requires_human_authority.py`
- Create: `aus-finops-ai-copilot/tests/security/test_enablement_cannot_bypass_domain_approvals.py`
- Create: `aus-finops-ai-copilot/docs/operations/plan09-final-gate-runbook.md`
- Create: `aus-finops-ai-copilot/docs/reports/plan09-controlled-enablement-template.md`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan09/final-gate-manifest.json`

**Interfaces:**

- Consumes: every Plan 01–08 verifier, Tasks 1–19 gate/evaluation/UAT/rehearsal/documentation
  evidence, exact repository/dependency/schema/config/dataset hashes, and current feature state.
- Produces: `verify_plan09.py` aggregate result, one content-free enablement request per capability,
  and validation of an external natural-human decision. It cannot approve domain objects or enable
  a feature directly.

- [ ] **Step 1: Write aggregate completeness tests**

Require every gate family, every traceability row, every Plan 01–08 completion gate, fresh command
attempt, expected artifact hash, schema/config/dataset version, and current feature-disabled state.
Require the Plan 01 experiment protocol hash, split-integrity receipt, registered candidate space,
trial/interval/agreement summaries and selection decision for every quality/capacity capability.
Reject stale evidence from another tree/config/dataset/protocol, post-holdout candidate expansion,
partial matrix, missing required scenario, required skip/XFAIL, or evidence containing protected
content.

- [ ] **Step 2: Write capability-isolation tests**

Each enablement request lists exact dependent gates and parameter decisions. A passing Web gate
cannot enable Agents; a passing Agent gate cannot enable Draft/export; passing core RAG cannot
enable experience; passing experience cannot activate an Alias or policy source. Failed/blocked
capability remains disabled without blocking unrelated already-passing capability.

- [ ] **Step 3: Write human-authority tests**

The runner and Codex create only a pending request. `approved_for_development` requires an explicit
decision by the user reviewing the evidence and the existing authorized human configuration
activation path. Agent/Worker/Service Account/test fixture cannot create that decision.
Domain-specific two-person approvals remain mandatory and are not replaced by project-level user
approval.

- [ ] **Step 4: Write no-premature-enablement tests**

Interrupt the verifier at every stage and assert feature flags remain disabled. Reject direct DB
update, environment override, unsigned JSON edit, stale manifest hash, stale CAS, or Kill Switch
bypass. A failed post-enable smoke engages the appropriate Kill Switch/rolls back the config
according to Task 17 and preserves audit.

- [ ] **Step 5: Run the full fresh static/unit/contract gate**

```powershell
python -m compileall -q apps packages scripts
python -m ruff check apps packages scripts tests
python -m mypy packages apps/api/app apps/worker/worker scripts
python scripts/validation/run_gate.py --family static_contract --family unit --family api_contract --family graph_contract --evidence-dir artifacts/validation/plan09/final
```

Expected: all commands exit 0 with no required skip and fresh evidence.

- [ ] **Step 6: Run the full real-service integration/security/reliability gate**

```powershell
python scripts/dev/bootstrap.py --project-name aus-finops-plan09-final
python scripts/validation/run_gate.py --family integration --family security_hard --family reliability --family migration_rehearsal --family milvus_rebuild_recovery --evidence-dir artifacts/validation/plan09/final
npm --prefix apps/web ci
npm --prefix apps/web run generate:api
git diff --exit-code -- apps/web/src/lib/api/generated.ts
npm --prefix apps/web run lint
npm --prefix apps/web run type-check
npm --prefix apps/web run test:unit
npm --prefix apps/web run build
npm --prefix apps/web run test:e2e
npm --prefix apps/web run test:a11y
```

Expected: all required real-service/browser gates pass and no fake/in-memory/eager substitute is
reported as integration evidence.

- [ ] **Step 7: Run quality/capacity/UAT/documentation gates**

```powershell
python scripts/validation/run_gate.py --family retrieval_quality --family agent_quality --family privacy_quality --family document_quality --family draft_compliance_quality --family load_capacity --family uat --family documentation_truth --evidence-dir artifacts/validation/plan09/final
python scripts/validation/validate_parameter_decisions.py --registry docs/validation/plan09-parameter-registry.yaml --evidence-root artifacts --write-report artifacts/validation/plan09/final/parameter-status.json
```

Expected: commands execute successfully. Any missing human UAT, business threshold, privacy/
retention/quota decision, or compatibility evidence leaves only its dependent capability
`blocked`.

- [ ] **Step 8: Build and verify the final evidence manifest**

```powershell
python scripts/verify_plan09.py --project-name aus-finops-plan09-final --evidence-dir artifacts/validation/plan09/final --write-manifest artifacts/validation/plan09/final-gate-manifest.json
python -m pytest tests/validation/test_plan09_aggregate_gate.py tests/security/test_enablement_requires_human_authority.py tests/security/test_enablement_cannot_bypass_domain_approvals.py -q
python scripts/validation/build_enablement_request.py --manifest artifacts/validation/plan09/final-gate-manifest.json --output-dir artifacts/validation/plan09/enablement-requests
```

Expected: manifest is internally valid and content-free. Requests are generated only for
capabilities whose dependencies pass; all others explicitly request `remain_disabled`.

- [ ] **Step 9: Stop for user review and explicit decision**

Present the final report, exact passing/failing/blocked gates, selected and unresolved parameters,
known limitations, residual risks, clean-install/recovery evidence, and Kill Switch procedure to
the user. Do not execute any activation command in the same step. Wait for explicit approval of
each requested development capability.

- [ ] **Step 10: Validate an approved decision and perform authorized activation**

Only after Step 9 approval, validate the immutable decision against the current manifest/tree/
configuration and pass it to the Plan 01 authorized configuration activation service with CAS.
Run capability-specific smoke and hard-security probes. On failure, stop/rollback using Task 17.
Capabilities without approval stay disabled.

```powershell
python scripts/validation/verify_enablement_decision.py --manifest artifacts/validation/plan09/final-gate-manifest.json --decisions artifacts/validation/plan09/enablement-decisions --write-report artifacts/validation/plan09/enablement-verification.json
python scripts/dev/smoke.py --project-name aus-finops-plan09-final --verify-authorized-feature-state
```

Expected: only explicitly approved passing capabilities are active; every activation and denial is
audited and configuration-version-bound.

- [ ] **Step 11: Record final evidence without overstating production readiness**

Fill `docs/reports/plan09-controlled-enablement-template.md` with exact commands/results/hashes,
capability states, UAT participants, unresolved decisions, known limitations, Kill Switch status,
and future-production requirements. The conclusion is limited to controlled development evidence.

- [ ] **Step 12: Commit**

```powershell
git add scripts/verify_plan09.py scripts/validation/build_enablement_request.py scripts/validation/verify_enablement_decision.py tests/validation/test_plan09_aggregate_gate.py tests/security/test_enablement_requires_human_authority.py tests/security/test_enablement_cannot_bypass_domain_approvals.py docs/operations/plan09-final-gate-runbook.md docs/reports/plan09-controlled-enablement-template.md artifacts/validation/plan09/final-gate-manifest.json
git commit -m "test: assemble controlled development enablement gate"
```

---

## Plan 09 Completion Gate

Plan 09 is complete only when:

- the gate catalog maps every design/`AGENTS.md` requirement and every Plan 01–08 completion gate
  to an exact command and immutable evidence reference;
- a clean isolated development installation is reproducible from pinned dependencies and contains
  no production customer data or default bypass identity;
- all ordinary logs, metrics, traces, SSE, reports, browser artifacts, queue payloads and
  checkpoints pass protected-content/secret leakage scans;
- metrics are low-cardinality, traces contain no bodies/prompts/query text, and observability never
  becomes business state or authorization evidence;
- open/closed/new Case, role, old output, old policy, and old `historical_case` migration behaviors
  reconcile without granting legacy content new trust;
- duplicate delivery, Dispatcher/Worker crash, lease expiry, heartbeat loss, checkpoint recovery,
  cancellation, SSE reconnect, dependency failure, and backlog recovery drills pass;
- all four Milvus Collection families rebuild from PostgreSQL authoritative Chunks, Strong
  readback/source reconciliation passes, and approved Alias rollback is reproducible;
- the pgvector baseline and Milvus candidate run independently on the same Gold Set, no provider
  mixing/fallback exists, and active pgvector writes/search are retired only after approved
  Milvus cutover evidence;
- every hard-security scenario passes with no waiver or required skip;
- retrieval, Agent, privacy, OCR, Draft/compliance, export, and historical-experience evaluations
  are configuration/dataset/version-bound and retain per-slice failures;
- Worker/concurrency/autoscaling/quota/SLO candidates are supported by bounded capacity and tenant-
  fairness evidence rather than guessed defaults;
- every unresolved model/retrieval/privacy/retention/quota/capacity/business parameter is
  explicitly `blocked` and its dependent feature remains disabled;
- real Case Handler, Compliance Reviewer, and Knowledge Manager UAT decisions exist for enabled
  business capabilities; System Administrator and Audit/Risk operational boundaries are exercised;
- feature configuration forward/rollback and global/tenant/feature Kill Switch drills preserve
  authoritative state and immutable audit;
- documentation distinguishes implemented, passing, enabled, blocked, legacy, and future work and
  makes no unsupported production-readiness claim;
- the user reviews the final evidence package before any controlled development activation;
- only individually approved passing capabilities are enabled, every other capability remains
  disabled, and future production deployment/migration/traffic/rollback still requires a separate
  plan and rehearsal.
