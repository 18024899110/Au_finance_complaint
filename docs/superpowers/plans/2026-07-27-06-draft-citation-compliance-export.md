# Draft, Citation, Compliance, Approval, and Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

Repository collaboration rules override the recommendation above: do not use subagents unless the
user explicitly approves them. Do not begin execution until the user has approved this plan, all
nine plans, and the final cross-plan review.

**Goal:** Build immutable, version-bound complaint Drafts with complete Citation and Compliance
validation, independent human approval, application-enforced copy/download/export gates, and
audited DOCX/PDF artifacts, then replace Plan 05's fail-closed Draft/Compliance ports.

**Architecture:** PostgreSQL stores immutable Draft content, ordered sections, basis snapshots,
Citations, Compliance evaluations/findings, human decisions, invalidations, export jobs, and audit
history. Draft and Compliance Agents only emit strict proposals; deterministic Domain Services
derive trusted scope, verify Evidence and snapshots, apply severity floors, control state
transitions, and open Plan 02 interrupts. A Case Handler submits an exact passed Draft as the first
human pair of eyes, and a different authorized Compliance Reviewer approves the exact
`draft_version_id + content_hash`; an asynchronous Export Worker rechecks that approval before
rendering and again before publishing an immutable artifact.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 async, Alembic, PostgreSQL 16,
Plan 01 RBAC/Audit/Configuration/Kill Switch, Plan 02 Run/Interrupt/Outbox/SSE, Plan 03 Evidence
Ledger and object storage, Plan 04 Retrieval Bundles, Plan 05 six-Agent Harness, Celery/Redis,
python-docx, a dependency-governed headless office PDF renderer behind a Provider contract,
pytest, pytest-asyncio, Ruff, mypy, and Docker Compose.

## Global Constraints

- Run Python, Alembic, Docker, npm, and test commands from `aus-finops-ai-copilot/` unless a task
  explicitly says otherwise. Run Git commands whose pathspec starts with `aus-finops-ai-copilot/`
  from the workspace root; switch directories explicitly instead of relying on an implicit cwd.
- The design specification and `AGENTS.md` are the Source of Truth. Existing code is migration
  evidence, not permission to preserve conflicting behavior.
- This plan consumes the approved contracts from Plans 01-05. If an implemented path or signature
  differs, record the code evidence and update the affected plans before substituting it.
- PostgreSQL is business truth. Celery delivery and result state are not approval, Compliance,
  Draft, export, or artifact truth.
- Draft content is never updated in place. Every Agent repair or human edit creates a complete new
  immutable Draft Version with an exact parent.
- Draft state changes are append-only events plus a CAS-controlled current-state projection; state
  history is never represented only by overwriting a status column.
- Every content change reruns complete Citation and Compliance validation. A “changed section only”
  generation optimization never means partial validation.
- Unchanged sections are copied by deterministic code and retain their exact normalized text. The
  model is not asked to regenerate preserved sections.
- Agent proposals cannot carry trusted tenant/Case/Run/actor fields, set approval, lower severity,
  waive Findings, mark Compliance passed, export, or write business tables.
- Every Draft Citation targets an active Plan 03 Evidence Item and an exact claim span in an exact
  Draft Section. Tenant experience from Plan 07 can influence style/approach only and can never
  satisfy a fact or policy Citation.
- Deterministic checks run before semantic checks. Model output may raise risk but can never lower
  the configured deterministic severity floor or make a hard block reviewable.
- `unsupported_claim`, unresolved `policy_gap`, stale Case/Evidence/policy basis, missing mandatory
  Citation, cross-tenant/scope mismatch, and non-reviewable hard blocks prevent approval and export.
- Critical Findings and hard security/regulatory boundaries cannot be waived by any human role.
- Case Handler, Compliance Reviewer, Knowledge Manager, System Administrator, and Audit/Risk Reader
  remain non-linear roles. System Administrator and Knowledge Manager receive no Draft body access
  by role. Service Accounts, Agents, and Workers cannot count as human approvers.
- Human approval is business-specific and does not reuse Plan 01's generic platform-administration
  `FourEyesApprovalService` as a fake Draft approval.
- The final approver must be a different natural person from both the Draft submitter and the human
  content author (when applicable). The submitter may also be that human author. Possessing
  multiple roles does not relax separation of duties.
- Reviewer edits are never “approve with edits.” An edit creates a new `human_edited` Draft Version,
  invalidates prior validation/approval, and must run through complete Citation and Compliance.
- Only the exact current Draft Version with effective Compliance `passed`, no effective blocking
  Finding, fresh basis, and current independent approval may be copied through the application,
  downloaded, or exported.
- A web/API application cannot prevent screenshots, manual retyping, browser developer tools, or
  operating-system capture once authorized text is displayed. This plan truthfully enforces
  application copy commands, download routes, export routes, capability flags, audit, and Plan 08
  UI controls; it does not claim DRM.
- First release exports DOCX and PDF only. No email, CRM, payment, complaint-platform delivery, or
  automatic transmission to the complainant is implemented. `DeliveryProvider` is disabled.
- Export rendering is asynchronous and idempotent. The API transaction creates the export job,
  Outbox event, audit event, and SSE event; Dispatcher sends only `export_job_id`.
- Export artifacts are immutable application-object-storage objects. Every download rechecks
  tenant/resource authorization and current approval validity; possession of an object key is not
  authorization. Downloads stream through an authenticated application endpoint; raw object-store
  presigned URLs are not returned because they cannot be revoked after approval invalidation.
- Exact LLM, template wording, office-renderer image, font package, layout, performance SLO, and
  business-quality thresholds are not guessed. Candidates follow Plan 01 dependency/configuration
  governance and are activated only with evaluation/UAT evidence.
- Draft/Compliance semantic quality uses the Plan 01 cross-plan experiment protocol and the Task 19
  versioned Gold Set/report. Integration tests and a model-as-judge score alone are not business
  quality evidence; Plan 09 must bind the report to real role-based UAT and approved thresholds.
- No raw Draft, Citation source text, Finding statement, reviewer reason, or exported content is
  placed in ordinary logs, SSE payloads, Outbox payloads, Celery arguments, checkpoint state, or
  metrics labels.
- Current work upgrades and validates the development environment only. Production topology,
  production data migration, traffic cutover, and production rollback remain separate future work.
- Preserve user changes and use forward-only, retryable, auditable database migrations. Do not
  destructively rewrite legacy Draft/Citation/Review records.

## Confirmed Workflow Semantics

### Human four-eyes meaning

For a normal complaint Draft, four eyes means two independent natural people:

1. a Case Handler with Case scope submits the exact passed Draft Version for approval; and
2. a different Compliance Reviewer with assigned Case scope approves or rejects that exact
   `draft_version_id + content_hash + compliance_evaluation_id`.

The Agent/Worker that generated the Draft is not the first approver. A Compliance Reviewer who
authored a human-edited version cannot approve that version; another Compliance Reviewer is
required. Reviewable Finding disposition and final approval may be performed by the same
Compliance Reviewer only when that person is still independent of the submitter/content author and
all dispositions are stored separately and rechecked by code.

### Draft templates and sections

`complaint_response_v1` is a development template contract with stable section keys:
`opening`, `complaint_summary`, `timeline`, `assessment`, `outcome`, `next_steps`, and `closing`.
The section registry, required/optional flags, display order, allowed heading labels, and rendering
layout are versioned configuration. Wording and activation require the Plan 05 evaluation plus
business UAT; code must not assume a tenant can silently change an already-created Draft's template.

### Human edits and Citation reconstruction

Saving a human edit persists a complete `human_edited` Draft Version in `validating` state and
creates a new Plan 02 Turn/Run. During that Run, the Draft Agent operates in citation-analysis mode:
it must return section text byte-for-byte equal to the stored human version while proposing
Citation intents. The Draft Domain adapter attaches validated Citations to that same version
rather than creating a duplicate content version. Any attempted model rewrite in this mode is
rejected. Compliance then validates the full version.

### Legacy behavior

The old `citations` table, temporary `draft_id`, mutable `ReviewTask.edited_draft`, mutable
approval action, Case AI snapshot fields, and old `POST /reviews/tasks/{id}/action` behavior do not
become new truth. They remain controlled read-only `legacy_reference` data. Active APIs and Agent
ports use only the new Draft domain.

---

## Contract and File Map

Create focused modules under:

```text
apps/api/app/
  domain/drafts/
    types.py
    commands.py
    state_machines.py
    canonicalization.py
    policies.py
  models/
    draft.py
    compliance.py
    draft_review.py
    export.py
  repositories/
    draft_repository.py
    compliance_repository.py
    draft_review_repository.py
    export_repository.py
  services/
    draft_service.py
    draft_diff_service.py
    draft_citation_service.py
    compliance_service.py
    draft_review_service.py
    draft_approval_service.py
    draft_invalidation_service.py
    export_service.py
    export_download_service.py
  providers/
    delivery/base.py
    delivery/disabled.py
  routers/
    drafts.py
    review_tasks.py
    exports.py
  schemas/
    drafts.py
    compliance.py
    draft_reviews.py
    exports.py
apps/worker/worker/
  agent/plan06_domain_ports.py
  export/renderer.py
  export/docx_renderer.py
  export/pdf_renderer.py
  tasks/export.py
packages/
  schemas/drafts.py
  schemas/compliance.py
  rendering/document.py
```

Core cross-plan interfaces finalized by this plan:

```python
class DraftDomainPort(Protocol):
    async def create_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef: ...


class ComplianceDomainPort(Protocol):
    async def evaluate_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: ComplianceAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef: ...


class DraftApprovalInvalidationPort(Protocol):
    async def invalidate_for_dependency_change(
        self,
        *,
        actor: AuthorizedActor,
        dependency_type: str,
        dependency_id: UUID,
        dependency_version: int,
        reason_code: str,
        operation_id: UUID,
    ) -> tuple[UUID, ...]: ...


class DeliveryProvider(Protocol):
    async def deliver(
        self,
        approved_draft_id: UUID,
        destination: DeliveryDestination,
    ) -> DeliveryReceipt: ...
```

`DisabledDeliveryProvider.deliver()` always raises typed `DELIVERY_NOT_CONFIGURED`; no route
exposes it in the first release.

## Task 1: Freeze Domain Vocabulary, Permissions, and Legacy Migration Gaps

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/domain/drafts/types.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/drafts/commands.py`
- Create: `aus-finops-ai-copilot/packages/schemas/drafts.py`
- Create: `aus-finops-ai-copilot/packages/schemas/compliance.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/security/permissions.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/security/policy.py`
- Create: `aus-finops-ai-copilot/docs/adr/012-immutable-draft-compliance-approval-export.md`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_draft_contracts.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_draft_permissions.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_legacy_draft_gap.py`

**Interfaces:**

```python
class DraftOrigin(StrEnum):
    AGENT_GENERATED = "agent_generated"
    HUMAN_EDITED = "human_edited"
    REPAIRED = "repaired"


class DraftLifecycleStatus(StrEnum):
    GENERATED = "generated"
    VALIDATING = "validating"
    REQUIRES_HUMAN_REVIEW = "requires_human_review"
    PASSED = "passed"
    APPROVAL_PENDING = "approval_pending"
    APPROVED = "approved"
    BLOCKED = "blocked"
    SUPERSEDED = "superseded"


class CitationRole(StrEnum):
    FACT = "fact"
    POLICY = "policy"


class ComplianceStatus(StrEnum):
    RUNNING = "running"
    REQUIRES_HUMAN_REVIEW = "requires_human_review"
    PASSED = "passed"
    BLOCKED = "blocked"


class FindingSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class FindingDisposition(StrEnum):
    ACCEPTED_REVIEWABLE_RISK = "accepted_reviewable_risk"
    REMEDIATED_BY_NEW_DRAFT = "remediated_by_new_draft"
    REJECTED = "rejected"


class ExportFormat(StrEnum):
    DOCX = "docx"
    PDF = "pdf"


class ExportJobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    RETRY_PENDING = "retry_pending"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


class DraftReviewTaskType(StrEnum):
    FACT_CONFLICT = "fact_conflict"
    POLICY_GAP = "policy_gap"
    REVIEWABLE_FINDING = "reviewable_finding"
    FINAL_APPROVAL = "final_approval"


class DraftReviewResolution(StrEnum):
    PROVIDE_DOMAIN_INPUT = "provide_domain_input"
    REQUEST_REVISION = "request_revision"
    ACCEPT_REVIEWABLE_RISK = "accept_reviewable_risk"
    REJECT_DRAFT = "reject_draft"


class DraftVersionRef(BaseModel):
    draft_version_id: UUID
    version_no: int
    content_hash: str
    state_version: int


class ComplianceEvaluationRef(BaseModel):
    evaluation_id: UUID
    draft_version_id: UUID
    evaluation_hash: str
    status: ComplianceStatus
    state_version: int


class DraftBasisSnapshotRef(BaseModel):
    snapshot_id: UUID
    snapshot_hash: str
    case_version: int
    fact_evidence_count: int
    policy_evidence_count: int


class BasisFreshnessResult(BaseModel):
    fresh: bool
    reason_codes: tuple[str, ...]
    current_case_version: int
    changed_evidence_ids: tuple[UUID, ...]


class DraftSectionView(BaseModel):
    section_id: UUID
    section_key: str
    ordinal: int
    heading_key: str
    text: str
    text_hash: str


class DraftContentCapabilities(BaseModel):
    can_copy: bool
    can_download: bool
    can_export: bool
    denial_reason_codes: tuple[str, ...]


class DraftView(BaseModel):
    version: DraftVersionRef
    origin: DraftOrigin
    parent_version_id: UUID | None
    basis: DraftBasisSnapshotRef
    sections: tuple[DraftSectionView, ...]
    capabilities: DraftContentCapabilities


class ManualSectionInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    section_key: str
    heading_key: str
    text: str


class DraftCitationSetRef(BaseModel):
    citation_set_id: UUID
    draft_version_id: UUID
    operation_id: UUID
    citation_count: int
    set_hash: str


class CitationValidationResult(BaseModel):
    complete: bool
    citation_set_hash: str
    required_claim_count: int
    cited_claim_count: int
    finding_codes: tuple[str, ...]


class DeterministicComplianceResult(BaseModel):
    draft_version_id: UUID
    ruleset_version: str
    result_hash: str
    finding_refs: tuple[DomainObjectRef, ...]
    hard_blocked: bool


class EffectiveComplianceResult(BaseModel):
    evaluation: ComplianceEvaluationRef
    effective_blocking_finding_ids: tuple[UUID, ...]
    warning_finding_ids: tuple[UUID, ...]
    accepted_reviewable_finding_ids: tuple[UUID, ...]


class DraftReviewResolutionRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    resolution: DraftReviewResolution
    reason: str
    support_artifact_id: UUID | None = None
    expected_task_version: int


class DraftApprovalSubmissionRef(BaseModel):
    submission_id: UUID
    draft_version_id: UUID
    content_hash: str
    compliance_evaluation_id: UUID


class DraftApprovalDecisionRef(BaseModel):
    decision_id: UUID
    submission_id: UUID
    decision: Literal["approve", "reject", "request_revision"]
    effective: bool


class ExportEligibilityProof(BaseModel):
    draft_version_id: UUID
    content_hash: str
    approval_decision_id: UUID
    compliance_evaluation_id: UUID
    basis_snapshot_hash: str
    proof_hash: str


class ExportJobRef(BaseModel):
    export_job_id: UUID
    status: ExportJobStatus
    format: ExportFormat
    version: int


class ClaimedExportJob(BaseModel):
    export_job_id: UUID
    draft_version_id: UUID
    format: ExportFormat
    lease_token: UUID
    attempt_no: int
    eligibility_proof: ExportEligibilityProof


class ApprovedCopyPayload(BaseModel):
    draft_version_id: UUID
    content_hash: str
    canonical_content: str
    audit_receipt_id: UUID


class ShortLivedDownloadGrant(BaseModel):
    grant_id: UUID
    plaintext_grant: str
    expires_at: datetime


class DeliveryDestination(BaseModel):
    destination_type: str
    opaque_destination_ref: str


class DeliveryReceipt(BaseModel):
    receipt_id: UUID
    status: Literal["delivered", "not_configured", "failed"]
```

`DomainObjectRef` and `TurnAcceptedResponse` are consumed unchanged from Plan 02. Plaintext
Draft/copy/download values are controlled response DTOs and are never allowed in Run State,
checkpoint, Outbox, Celery payload, SSE, Audit summary, or ordinary log.

Add exact permissions:

```text
draft.read
draft.edit
draft.submit
draft.approve
draft.copy
draft.export
compliance.finding.read
compliance.finding.resolve
export.read
```

Case Handler receives scoped read/edit/submit/copy/export. Compliance Reviewer receives scoped
Draft/Finding read, Finding resolve, and Draft approve. Copy/export permissions still require the
approved-version domain gate. Audit/Risk Reader receives read only when an explicit Case resource
grant permits it. Knowledge Manager and System Administrator receive none of these by role.

- [ ] **Step 1: Write strict enum, DTO, and forbidden-field tests**

Test frozen models, `extra="forbid"`, exact enums, no trusted tenant/Case/Run/actor/approval fields
in Agent proposals, no raw Draft in reference DTOs, and deterministic serialization.

- [ ] **Step 2: Write non-linear permission tests**

Test the role mapping above, multi-role users, explicit resource grants, inactive grants,
System Administrator denial, same natural person with multiple roles, and unknown permission
failure. Prove `draft.export` alone cannot bypass domain eligibility.

- [ ] **Step 3: Write legacy gap assertions**

Assert the old Citation `draft_id` has no Draft FK, old ReviewTask stores mutable
`edited_draft/action/status`, old router has local role checks, and old graph writes draft/citation
data directly. Record each as a migration gap; do not alter business code in this step.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/drafts/test_draft_contracts.py apps/api/tests/security/test_draft_permissions.py tests/migration/test_legacy_draft_gap.py -q
```

Expected: FAIL because the new contracts and permissions do not exist.

- [ ] **Step 5: Implement vocabulary, permissions, and ADR**

The ADR records immutable versions, full validation, business-specific four-eyes approval,
application copy/export limits, asynchronous rendering, disabled delivery, and legacy quarantine.
Do not add wildcard roles or approval-by-Agent fields.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/drafts/test_draft_contracts.py apps/api/tests/security/test_draft_permissions.py tests/migration/test_legacy_draft_gap.py -q
python -m ruff check apps/api/app/domain/drafts packages/schemas apps/api/tests/drafts apps/api/tests/security/test_draft_permissions.py
python -m mypy apps/api/app/domain/drafts packages/schemas/drafts.py packages/schemas/compliance.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/domain/drafts aus-finops-ai-copilot/packages/schemas aus-finops-ai-copilot/apps/api/app/security aus-finops-ai-copilot/apps/api/tests/drafts aus-finops-ai-copilot/apps/api/tests/security/test_draft_permissions.py aus-finops-ai-copilot/tests/migration/test_legacy_draft_gap.py aus-finops-ai-copilot/docs/adr/012-immutable-draft-compliance-approval-export.md
git commit -m "feat: define immutable draft domain contracts"
```

## Task 2: Add the Expand-Phase Draft, Compliance, Review, and Export Schema

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/models/draft.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/compliance.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/draft_review.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/export.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0007_draft_compliance_export_expand.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/migrations/test_plan06_schema.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/migrations/test_plan06_forward_only.py`

**Schema:**

- `draft_template_versions`: immutable template key/version, ordered section contract JSON,
  rendering config reference/hash, lifecycle, creator, timestamps.
- `draft_versions`: tenant/Case/Conversation/Turn/Run, parent ID, monotonic Case-local version number,
  origin, template version, canonical full content, content hash, basis snapshot ID/hash,
  creator type/ID, human content author ID, creation operation ID, created time.
- `draft_sections`: immutable Draft FK, stable section key, ordinal, heading key, canonical text,
  text hash, build mode (`generated/copied/human_edited`), source parent-section ID, created time.
- `draft_basis_snapshots`: immutable Case version, Evidence snapshot hash, active fact/policy
  Evidence counts, policy applicability signature, configuration/prompt/model references and hash.
- `draft_basis_items`: immutable snapshot-to-Evidence ID/version/content hash/citation role rows.
- `draft_version_states`: one CAS projection per Draft with lifecycle status, latest Compliance
  evaluation ID, state version, updated time.
- `draft_version_events`: append-only from/to status, reason code, actor type/ID, operation ID,
  safe metadata, timestamp.
- alter Plan 03 `draft_citations`: add non-null composite Draft/Section/Evidence foreign keys for
  new rows, claim start/end offsets, exact claim/span hash, Evidence version/content hash,
  citation role, validation operation ID, created time. Legacy rows remain in old `citations`.
- `compliance_evaluations`: immutable Draft/hash/basis, run, attempt, ruleset/model/prompt versions,
  deterministic result hash, semantic result hash, final status/hash, created time.
- `compliance_findings`: immutable evaluation/Draft/section, type, severity floor/final severity,
  blocking/reviewable/hard-block flags, statement/reason/required action, Evidence refs hash,
  origin (`deterministic/semantic`), fingerprint, created time.
- `compliance_finding_evidence`: immutable Finding-to-Evidence rows.
- `compliance_finding_dispositions`: append-only exact Finding/Draft/evaluation, decision, human
  actor, signed reason, controlled supporting-material reference, created time.
- `draft_review_tasks`: immutable task identity/type/domain target/assignee/snapshot/status reference.
- `draft_review_task_states`: one CAS current-state projection per task.
- `draft_review_task_events`: append-only assignment, resolution, cancellation, supersession events.
- `draft_approval_submissions`: immutable Draft/hash/evaluation/basis, submitting Case Handler,
  signed reason, operation ID, created time.
- `draft_approval_decisions`: immutable submission/Draft/hash/evaluation/basis, approving/rejecting
  Compliance Reviewer, decision, signed reason, operation ID, created time.
- `draft_approval_invalidations`: append-only approval decision, dependency type/ID/version,
  reason code, source event/operation, created time.
- `export_jobs`: mutable operational projection with tenant/Case/Draft/hash/approval decision,
  format, status, idempotency key, lease/heartbeat/attempt/error/available/completed timestamps,
  version.
- `export_attempts`: append-only job attempt/worker/renderer/config/result/error metadata.
- `export_artifacts`: immutable job/Draft/hash/approval, format, opaque object reference, checksum,
  size, renderer/template/font config versions, created time.
- `export_download_grants`: hashed opaque application token, artifact/actor/approval binding,
  expiry/status/version and timestamps; plaintext token is returned once and never logged.
- `export_download_receipts`: append-only actor/artifact/authorization proof/result/timestamp.

**Database enforcement:**

- tenant-leading composite foreign keys across every Draft, Evidence, review, and export relation;
- unique Draft version number per `(tenant_id, case_id)` and unique creation operation;
- parent must belong to the same tenant/Case and have a lower version number;
- unique section key/ordinal per Draft and valid copied-section parent ownership;
- unique basis item per snapshot/Evidence/role and exact snapshot hash inputs;
- one state projection per Draft with non-negative CAS version;
- append-only triggers for versions, sections, basis, citations, evaluations, findings,
  dispositions, submissions, decisions, invalidations, attempts, artifacts, and receipts;
- one effective Citation operation per Draft claim span/Evidence/role;
- one Finding fingerprint per evaluation;
- one open review task per domain target/type;
- one state projection per review task with legal transition checks and non-negative CAS version;
- one pending submission per Draft hash/evaluation and one terminal decision per submission;
- a database constraint trigger verifies that decision actor differs from submission actor and
  human content author, with the Domain Service performing the same check before insert;
- unique export idempotency key and one successful artifact per Draft/hash/approval/format;
- paired lease owner/token/expiry/heartbeat checks and Watchdog indexes;
- no cascade deletion from Case/Draft/Evidence to immutable history;
- encrypted/controlled reference columns only for supporting material and objects.

- [ ] **Step 1: Write migration shape and database-constraint tests**

Test all tables, indexes, foreign keys, append-only triggers, tenant mismatch, parent mismatch,
duplicate section/order, stale Citation Evidence version, same-person decision, duplicate export,
lease pairing, and forbidden cascade deletion.

- [ ] **Step 2: Write retry and forward-only tests**

Run upgrade twice against a production-shaped baseline, prove the second run is harmless, and prove
legacy Citation/Review rows are unchanged. The downgrade must fail with a documented forward-only
exception after recording why immutable compliance history cannot be safely collapsed.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/migrations/test_plan06_schema.py apps/api/tests/migrations/test_plan06_forward_only.py -q
```

Expected: FAIL because revision `0007` and models do not exist.

- [ ] **Step 4: Implement expand migration and models**

Use PostgreSQL constraints/triggers for invariants that must survive alternate callers. Keep
operational projections mutable only through services; never make immutable content mutable for
ORM convenience.

- [ ] **Step 5: Verify migration**

```powershell
python -m pytest apps/api/tests/migrations/test_plan06_schema.py apps/api/tests/migrations/test_plan06_forward_only.py -q
alembic -c apps/api/alembic.ini upgrade head
alembic -c apps/api/alembic.ini current
python -m ruff check apps/api/app/models apps/api/alembic/versions/0007_draft_compliance_export_expand.py
```

Expected: tests pass and Alembic reports exactly one head at revision `0007`.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/models aus-finops-ai-copilot/apps/api/alembic/versions/0007_draft_compliance_export_expand.py aus-finops-ai-copilot/apps/api/tests/migrations
git commit -m "feat: add draft compliance and export schema"
```

## Task 3: Implement Canonical Draft Content, Template, and State Rules

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/domain/drafts/canonicalization.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/drafts/state_machines.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/drafts/policies.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_draft_canonicalization.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_draft_state_machine.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_draft_template.py`

**Interfaces:**

```python
@dataclass(frozen=True, slots=True)
class CanonicalDraftSection:
    section_key: str
    ordinal: int
    heading_key: str
    text: str


@dataclass(frozen=True, slots=True)
class CanonicalDraftDocument:
    template_key: str
    template_version: int
    sections: tuple[CanonicalDraftSection, ...]
    canonical_content: str
    content_hash: str


@dataclass(frozen=True, slots=True)
class DraftTransition:
    current: DraftLifecycleStatus
    target: DraftLifecycleStatus
    reason_code: str


def canonicalize_draft(
    *,
    template_key: str,
    template_version: int,
    sections: Sequence[CanonicalDraftSection],
) -> CanonicalDraftDocument: ...


def transition_draft(
    *,
    current: DraftLifecycleStatus,
    target: DraftLifecycleStatus,
    reason_code: str,
) -> DraftTransition: ...
```

- [ ] **Step 1: Write canonicalization tests**

Test stable UTF-8, Unicode normalization, line endings, trailing whitespace, stable section order,
duplicate/missing required section rejection, content and section hashes, empty optional sections,
and identical hashes across processes. Canonicalization must not silently rewrite semantic text.

- [ ] **Step 2: Write state-machine tests**

Cover every legal edge:

```text
generated → validating
validating → passed | requires_human_review | blocked
requires_human_review → validating | superseded
passed → approval_pending | superseded
approval_pending → approved | passed | blocked | superseded
approved → superseded
blocked → superseded
```

Reject direct generated-to-approved, blocked-to-approved, exported-as-Draft-state, and repeated
non-idempotent transitions.

- [ ] **Step 3: Write development-template tests**

Validate the seven stable keys, ordinal uniqueness, required/optional flags, versioned renderer
reference, and that a later template cannot mutate an existing version.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/drafts/test_draft_canonicalization.py apps/api/tests/drafts/test_draft_state_machine.py apps/api/tests/drafts/test_draft_template.py -q
```

Expected: FAIL because canonicalization and state policies do not exist.

- [ ] **Step 5: Implement pure deterministic rules**

Keep these functions free of database, model, clock, locale, and network behavior. Return typed
errors with stable reason codes.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/drafts/test_draft_canonicalization.py apps/api/tests/drafts/test_draft_state_machine.py apps/api/tests/drafts/test_draft_template.py -q
python -m ruff check apps/api/app/domain/drafts apps/api/tests/drafts
python -m mypy apps/api/app/domain/drafts
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/domain/drafts aus-finops-ai-copilot/apps/api/tests/drafts
git commit -m "feat: enforce canonical draft state rules"
```

## Task 4: Build Immutable Draft Repository and Basis Snapshot Service

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/draft_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/draft_basis_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/draft_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_draft_basis_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_draft_service.py`

**Interfaces:**

```python
class DraftBasisService:
    async def capture(
        self,
        *,
        actor: AuthorizedActor,
        trusted_context: TrustedRunContext,
        fact_evidence_ids: Sequence[UUID],
        policy_evidence_ids: Sequence[UUID],
        policy_applicability_signature: str,
        operation_id: UUID,
    ) -> DraftBasisSnapshotRef: ...

    async def assert_fresh(
        self,
        *,
        snapshot_id: UUID,
        tenant_id: UUID,
        case_id: UUID,
    ) -> BasisFreshnessResult: ...


class DraftService:
    async def create_from_agent(
        self,
        *,
        trusted_context: TrustedRunContext,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> DraftVersionRef: ...

    async def get_version(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
    ) -> DraftView: ...
```

- [ ] **Step 1: Write basis scope/freshness tests**

Cover current Case version, active Evidence only, fact versus policy role, withdrawn/superseded
Evidence, wrong tenant/Case, policy applicability signature, exact item versions/hashes, repeated
operation, Evidence mutation after snapshot, and no tenant experience as Citation basis.

- [ ] **Step 2: Write immutable creation and idempotency tests**

Cover first version, parent version, monotonic version allocation under concurrency, full section
partition, model-supplied scope ignored, preserved-section exact copy, affected-section generation,
missing required Evidence, prohibited commitment codes, operation replay, transaction rollback,
and attempt to mutate an existing Draft.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/drafts/test_draft_basis_service.py apps/api/tests/drafts/test_draft_service.py -q
```

Expected: FAIL because repositories/services do not exist.

- [ ] **Step 4: Implement basis capture and immutable creation**

Lock the Case Draft sequence row, load scope from trusted context, validate every Evidence item
through Plan 03 services, capture one immutable basis, build/copy sections, canonicalize, and insert
version/state/event in one transaction. Repeated `operation_id` returns the original reference.
Do not expose repository mutation methods outside the Draft unit of work.

- [ ] **Step 5: Verify**

```powershell
python -m pytest apps/api/tests/drafts/test_draft_basis_service.py apps/api/tests/drafts/test_draft_service.py -q
python -m ruff check apps/api/app/repositories/draft_repository.py apps/api/app/services/draft_basis_service.py apps/api/app/services/draft_service.py apps/api/tests/drafts
python -m mypy apps/api/app/repositories/draft_repository.py apps/api/app/services/draft_basis_service.py apps/api/app/services/draft_service.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/repositories/draft_repository.py aus-finops-ai-copilot/apps/api/app/services/draft_basis_service.py aus-finops-ai-copilot/apps/api/app/services/draft_service.py aus-finops-ai-copilot/apps/api/tests/drafts
git commit -m "feat: create immutable grounded draft versions"
```

## Task 5: Implement Section-Preserving Revisions and Deterministic Diff

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/draft_diff_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_draft_section_revision.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_draft_diff_service.py`

**Interfaces:**

```python
class DraftSectionDiff(BaseModel):
    section_key: str
    change: Literal["added", "removed", "modified", "unchanged"]
    base_text_hash: str | None
    target_text_hash: str | None
    operations: tuple[str, ...]


class DraftDiff(BaseModel):
    base_draft_version_id: UUID
    target_draft_version_id: UUID
    base_content_hash: str
    target_content_hash: str
    sections: tuple[DraftSectionDiff, ...]


class DraftDiffService:
    async def compare(
        self,
        *,
        actor: AuthorizedActor,
        base_draft_version_id: UUID,
        target_draft_version_id: UUID,
    ) -> DraftDiff: ...
```

`DraftDiff` returns section-level `added/removed/modified/unchanged`, stable text operations for
modified sections, base/target hashes, and no hidden model reasoning.

- [ ] **Step 1: Write preserved-section regression tests**

Generate a revision affecting `timeline` and `outcome`; assert all preserved section canonical text
and hashes match the base, copied section rows reference the exact base rows, and the model cannot
smuggle preserved-section replacements.

- [ ] **Step 2: Write deterministic Diff tests**

Cover same version, direct parent, non-parent versions from the same Case, cross-Case/tenant denial,
section add/remove/modify, Unicode/line endings, and stable output ordering/hashes.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/drafts/test_draft_section_revision.py apps/api/tests/drafts/test_draft_diff_service.py -q
```

Expected: FAIL because section-copy enforcement and Diff service do not exist.

- [ ] **Step 4: Implement exact-copy and Diff behavior**

Use canonical stored sections, never regenerate preserved content, and never call an LLM from Diff.
Reads require both versions to pass tenant/Case resource authorization.

- [ ] **Step 5: Verify**

```powershell
python -m pytest apps/api/tests/drafts/test_draft_section_revision.py apps/api/tests/drafts/test_draft_diff_service.py -q
python -m ruff check apps/api/app/services/draft_diff_service.py apps/api/tests/drafts/test_draft_section_revision.py apps/api/tests/drafts/test_draft_diff_service.py
python -m mypy apps/api/app/services/draft_diff_service.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/draft_diff_service.py aus-finops-ai-copilot/apps/api/tests/drafts
git commit -m "feat: preserve draft sections and compute deterministic diffs"
```

## Task 6: Save Human Edits as New Versions and Start Full Validation

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/manual_draft_edit_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/conversation_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_manual_draft_edit.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_manual_edit_turn.py`

**Interfaces:**

```python
class ManualDraftEditService:
    async def save_and_start_validation(
        self,
        *,
        actor: AuthorizedActor,
        base_draft_version_id: UUID,
        sections: Sequence[ManualSectionInput],
        base_content_hash: str,
        client_request_id: UUID,
    ) -> TurnAcceptedResponse: ...
```

- [ ] **Step 1: Write authorization, CAS, and immutable-edit tests**

Cover Case Handler scope, Compliance Reviewer without `draft.edit`, active Turn rejection, stale
base hash, wrong Case/tenant, required section deletion, content limits, no-op edit, duplicate
client request, concurrent edits, and new `human_edited` version with exact parent/author.

- [ ] **Step 2: Write atomic Turn/Run/Outbox tests**

Assert the new Draft, sections, state/event, user action message/reference, Turn, Run, initial SSE
event, Audit, and `agent.run.requested` Outbox commit or roll back together. Celery receives no raw
Draft and is not called by the API transaction.

- [ ] **Step 3: Write citation-analysis-mode tests**

The Run intent is trusted `manual_draft_validation`. The Draft Agent must return all stored section
text exactly; the adapter rejects any byte/normalized-text change, attaches Citations to the same
human version, and does not create another Draft Version.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/drafts/test_manual_draft_edit.py apps/api/tests/drafts/test_manual_edit_turn.py -q
```

Expected: FAIL because the manual-edit orchestration does not exist.

- [ ] **Step 5: Implement atomic save and validation Run**

Use the Plan 02 one-active-Turn constraint and idempotency ledger. Store the complete human content
only in Draft tables; Conversation/Run/checkpoint/Outbox contain references and hashes.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/drafts/test_manual_draft_edit.py apps/api/tests/drafts/test_manual_edit_turn.py -q
python -m ruff check apps/api/app/services/manual_draft_edit_service.py apps/api/app/services/conversation_service.py apps/api/tests/drafts
python -m mypy apps/api/app/services/manual_draft_edit_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/manual_draft_edit_service.py aus-finops-ai-copilot/apps/api/app/services/conversation_service.py aus-finops-ai-copilot/apps/api/tests/drafts
git commit -m "feat: validate immutable human draft edits"
```

## Task 7: Materialize and Deterministically Validate Complete Citations

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/draft_citation_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/draft_citation_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/citation_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/citations/test_draft_citation_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/citations/test_citation_completeness.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/citations/test_legacy_citation_adapter.py`

**Interfaces:**

```python
class DraftCitationService:
    async def materialize(
        self,
        *,
        trusted_context: TrustedRunContext,
        draft_version_id: UUID,
        citation_intents: Sequence[DraftCitationIntent],
        operation_id: UUID,
    ) -> DraftCitationSetRef: ...

    async def validate_complete(
        self,
        *,
        draft_version_id: UUID,
        ruleset_version: str,
    ) -> CitationValidationResult: ...
```

- [ ] **Step 1: Write scope, span, role, and Evidence tests**

Cover exact claim occurrence, ambiguous repeated text requiring explicit offsets derived by the
service, claim outside section, stale section hash, wrong Draft, wrong tenant/Case, inactive or
superseded Evidence, stale Evidence hash, fact/policy role mismatch, source locator loss, duplicate
intent, repeated operation, and attempts to cite tenant experience.

- [ ] **Step 2: Write complete-coverage tests**

Use a versioned deterministic claim classifier to identify citation-required factual/policy
sentences and allowed non-claim prose. Test opening/closing pleasantries, qualified customer
assertions, monetary/date claims, policy obligations, recommendations, unsupported certainty,
multi-Evidence support, and missing Citation. Candidate thresholds are evaluation-controlled; an
unknown classification fails safe as citation-required.

- [ ] **Step 3: Write legacy adapter tests**

New active reads use `draft_citations`. Old `CitationRepository` can expose sanitized
`legacy_reference` records only through an explicitly named adapter and cannot return them as
verified support for a new Draft.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/citations/test_draft_citation_service.py apps/api/tests/citations/test_citation_completeness.py apps/api/tests/citations/test_legacy_citation_adapter.py -q
```

Expected: FAIL because Citation materialization/coverage services do not exist.

- [ ] **Step 5: Implement trusted Citation materialization**

Derive scope from the Run and Draft, load Evidence through Plan 03, locate the exact canonical claim
span, store immutable version/hash bindings, and return IDs only. Never trust denormalized source
titles or verification flags supplied by the model.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/citations -q
python -m ruff check apps/api/app/repositories/draft_citation_repository.py apps/api/app/services/draft_citation_service.py apps/api/tests/citations
python -m mypy apps/api/app/repositories/draft_citation_repository.py apps/api/app/services/draft_citation_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/repositories/draft_citation_repository.py aus-finops-ai-copilot/apps/api/app/repositories/citation_repository.py aus-finops-ai-copilot/apps/api/app/services/draft_citation_service.py aus-finops-ai-copilot/apps/api/tests/citations
git commit -m "feat: bind complete citations to immutable drafts"
```

## Task 8: Implement Deterministic Compliance Rules and Severity Floors

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/domain/compliance/rules.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/compliance/severity.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/compliance/types.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/deterministic_compliance_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/compliance/test_deterministic_rules.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/compliance/test_severity_floor.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/compliance/test_compliance_scope.py`

**Interfaces:**

```python
class ComplianceRuleSet(BaseModel):
    ruleset_version: str
    finding_severity_floors: Mapping[str, FindingSeverity]
    reviewable_finding_types: frozenset[str]
    hard_block_finding_types: frozenset[str]
    ruleset_hash: str


class EffectiveFindingPolicy(BaseModel):
    severity: FindingSeverity
    blocking: bool
    reviewable: bool
    hard_block: bool


class DeterministicComplianceService:
    async def evaluate(
        self,
        *,
        trusted_context: TrustedRunContext,
        draft_version_id: UUID,
        ruleset_version: str,
        operation_id: UUID,
    ) -> DeterministicComplianceResult: ...


def apply_severity_floor(
    *,
    finding_type: str,
    proposed: FindingSeverity,
    ruleset: ComplianceRuleSet,
) -> EffectiveFindingPolicy: ...
```

- [ ] **Step 1: Write mandatory-rule tests**

Cover Citation completeness/scope, active Evidence, high-materiality unverified/disputed certainty,
`unsupported_claim`, unresolved `policy_gap`, policy version/applicability date, official-policy
conflict, prohibited commitments, sensitive export content, stale Case/Evidence basis, missing
approval-bypass attempts at finalization/export, cross-tenant references, and tenant experience used
as fact/policy Citation. Pre-approval Draft validation does not fail merely because final human
approval has not happened yet.

- [ ] **Step 2: Write severity-floor and reviewability tests**

Test Critical always non-reviewable blocking, configured High floor, reviewable versus
non-reviewable High, blocking Medium configuration, warning Low, unknown finding type fail-safe,
and model attempts to lower severity/blocking/hard-block state.

- [ ] **Step 3: Write deterministic-before-model tests**

When deterministic scope/safety checks fail, assert no Model Gateway call occurs. The service
returns stable Finding fingerprints and no raw Draft in logs/events.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/compliance/test_deterministic_rules.py apps/api/tests/compliance/test_severity_floor.py apps/api/tests/compliance/test_compliance_scope.py -q
```

Expected: FAIL because Compliance rules do not exist.

- [ ] **Step 5: Implement versioned pure rules and service**

Rules consume stored Draft/Citation/Evidence/policy snapshots. They never parse authorization from
prompt output, and no configuration may downgrade the hard minimums in `AGENTS.md`.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/compliance/test_deterministic_rules.py apps/api/tests/compliance/test_severity_floor.py apps/api/tests/compliance/test_compliance_scope.py -q
python -m ruff check apps/api/app/domain/compliance apps/api/app/services/deterministic_compliance_service.py apps/api/tests/compliance
python -m mypy apps/api/app/domain/compliance apps/api/app/services/deterministic_compliance_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/domain/compliance aus-finops-ai-copilot/apps/api/app/services/deterministic_compliance_service.py aus-finops-ai-copilot/apps/api/tests/compliance
git commit -m "feat: enforce deterministic compliance floors"
```

## Task 9: Persist Semantic Findings and Compute the Effective Compliance Result

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/compliance_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/compliance_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/compliance/test_compliance_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/compliance/test_semantic_finding_merge.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/compliance/test_finding_idempotency.py`

**Interfaces:**

```python
class ComplianceService:
    async def evaluate_candidate(
        self,
        *,
        trusted_context: TrustedRunContext,
        proposal: ComplianceAgentProposal,
        deterministic_result: DeterministicComplianceResult,
        operation_id: UUID,
    ) -> ComplianceEvaluationRef: ...

    async def get_effective_result(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
    ) -> EffectiveComplianceResult: ...
```

- [ ] **Step 1: Write semantic proposal validation tests**

Cover exact Draft ID, allowed section, statement location, Evidence ownership, stable reason code,
suggested wording as non-authoritative, duplicate semantic/deterministic findings, model-raised
severity, model-lowered severity rejection, extra fields, and stale deterministic result. Fixtures
cover exaggeration, implicit legal commitment, Evidence contradiction, omitted qualification or
exception, inappropriate blame/discriminatory/unprofessional wording, and failure to address the
complaint's core issue.

- [ ] **Step 2: Write immutable evaluation and final-status tests**

Test no findings, warnings only, reviewable blocking Findings, non-reviewable hard block, partial
transaction rollback, duplicate operation, concurrent evaluation, evaluation hash stability, and
new full evaluation after any Draft change.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/compliance/test_compliance_service.py apps/api/tests/compliance/test_semantic_finding_merge.py apps/api/tests/compliance/test_finding_idempotency.py -q
```

Expected: FAIL because Compliance persistence does not exist.

- [ ] **Step 4: Implement merge and persistence**

Persist the evaluation and Findings, compute the effective status with deterministic floors, then
append the Draft state/event with CAS in one transaction. Finding statement/action text remains in
controlled business storage; safe SSE events contain counts and severity only.

- [ ] **Step 5: Verify**

```powershell
python -m pytest apps/api/tests/compliance -q
python -m ruff check apps/api/app/repositories/compliance_repository.py apps/api/app/services/compliance_service.py apps/api/tests/compliance
python -m mypy apps/api/app/repositories/compliance_repository.py apps/api/app/services/compliance_service.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/repositories/compliance_repository.py aus-finops-ai-copilot/apps/api/app/services/compliance_service.py aus-finops-ai-copilot/apps/api/tests/compliance
git commit -m "feat: persist effective compliance findings"
```

## Task 10: Replace Plan 05 Disabled Ports and Enforce the Two-Repair Boundary

**Files:**
- Create: `aus-finops-ai-copilot/apps/worker/worker/agent/plan06_domain_ports.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/agent/dependencies.py`
- Modify: `aus-finops-ai-copilot/packages/agent_graph/nodes/draft.py`
- Modify: `aus-finops-ai-copilot/packages/agent_graph/nodes/compliance.py`
- Modify: `aus-finops-ai-copilot/packages/agent_graph/routing.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/agent/test_plan06_domain_ports.py`
- Create: `aus-finops-ai-copilot/tests/agent_graph/test_full_draft_compliance_cycle.py`
- Modify: `aus-finops-ai-copilot/tests/agent_graph/test_draft_repair_boundary.py`

**Interfaces:**

```python
class Plan06DraftDomainAdapter(DraftDomainPort):
    async def create_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef: ...


class Plan06ComplianceDomainAdapter(ComplianceDomainPort):
    async def evaluate_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: ComplianceAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef: ...
```

- [ ] **Step 1: Write adapter and transaction-boundary tests**

Assert adapters derive scope from trusted context, call only Domain Services, return reference-only
results, never write repositories directly, and replay the same node operation without duplicate
Draft/Citation/Evaluation rows.

- [ ] **Step 2: Write end-to-end repair tests**

Cover first Draft pass, one repair, two repairs, forbidden third repair, unchanged-section copying,
full Citation/Compliance each round, unresolved reviewable result interrupt, non-reviewable hard
block, model/schema failure, crash after domain commit before checkpoint, and resume without
duplicate writes.

- [ ] **Step 3: Write manual-edit citation-analysis tests**

For `manual_draft_validation`, validate exact stored content and attach Citation/Compliance to the
same version. Reject a model rewrite and route to safe human review rather than silently replacing
the edit.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/worker/tests/agent/test_plan06_domain_ports.py tests/agent_graph/test_full_draft_compliance_cycle.py tests/agent_graph/test_draft_repair_boundary.py -q
```

Expected: FAIL because real adapters are not installed.

- [ ] **Step 5: Implement adapters and bounded routing**

Sequence each cycle as basis/Draft → Citations → deterministic Compliance → semantic Compliance.
The graph stores only result refs/hashes. Retain the Plan 05 disabled adapters as explicit
fail-closed fallback when the Plan 06 capability gate is off.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/worker/tests/agent/test_plan06_domain_ports.py tests/agent_graph/test_full_draft_compliance_cycle.py tests/agent_graph/test_draft_repair_boundary.py -q
python -m ruff check apps/worker/worker/agent/plan06_domain_ports.py packages/agent_graph apps/worker/tests/agent tests/agent_graph
python -m mypy apps/worker/worker/agent/plan06_domain_ports.py packages/agent_graph
```

Expected: all commands exit 0 and capability-off remains fail closed.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/worker/worker/agent aus-finops-ai-copilot/packages/agent_graph aus-finops-ai-copilot/apps/worker/tests/agent aus-finops-ai-copilot/tests/agent_graph
git commit -m "feat: connect draft and compliance domain ports"
```

## Task 11: Create Typed Human Review Tasks and Same-Run Interrupt/Resume

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/domain/reviews/types.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/draft_review_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/draft_review_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/reviews/test_draft_review_tasks.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/reviews/test_finding_disposition.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/integration/test_draft_review_interrupt.py`

**Interfaces:**

```python
class DraftReviewService:
    async def open_for_compliance(
        self,
        *,
        trusted_context: TrustedRunContext,
        evaluation_id: UUID,
        operation_id: UUID,
    ) -> RuntimeInterruptRef: ...

    async def resolve(
        self,
        *,
        actor: AuthorizedActor,
        task_id: UUID,
        resolution: DraftReviewResolutionRequest,
        client_request_id: UUID,
    ) -> UUID: ...
```

- [ ] **Step 1: Write typed-task and assignment tests**

Cover exact Draft/evaluation/hash target, task type, assigned Compliance Reviewer Case scope,
duplicate open task, stale target, inactive/revoked assignment, Case Handler read/resolve denial,
System Administrator denial, and no arbitrary generic JSON resolution.

- [ ] **Step 2: Write Finding disposition tests**

Allow only reviewable Findings, require `compliance.finding.resolve`, independent human identity,
signed reason, controlled support reference when required, exact Finding/evaluation/hash, and one
terminal disposition. Reject Critical, hard-block, unsupported claim, policy gap waiver, stale
Finding, self-authored human Draft, and direct mutation of Finding severity/blocking.

- [ ] **Step 3: Write interrupt/resume tests**

Before interrupt: domain writes and checkpoint committed, typed task created, Run transitions to
`awaiting_human`, lease released, active Turn retained, safe SSE emitted. Resolution writes Audit
and domain result, then Plan 02 resumes the same `run_id/thread_id`; cancelled/terminal Runs cannot
resume.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/reviews/test_draft_review_tasks.py apps/api/tests/reviews/test_finding_disposition.py apps/worker/tests/integration/test_draft_review_interrupt.py -q
```

Expected: FAIL because typed Draft review services do not exist.

- [ ] **Step 5: Implement tasks, dispositions, and interrupt bridge**

Do not reuse the old mutable action endpoint. Domain resolution is append-only, recalculates the
effective Compliance result, and passes only a `DomainResultRef` to Plan 02 resume.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/reviews/test_draft_review_tasks.py apps/api/tests/reviews/test_finding_disposition.py apps/worker/tests/integration/test_draft_review_interrupt.py -q
python -m ruff check apps/api/app/domain/reviews apps/api/app/repositories/draft_review_repository.py apps/api/app/services/draft_review_service.py apps/api/tests/reviews apps/worker/tests/integration/test_draft_review_interrupt.py
python -m mypy apps/api/app/domain/reviews apps/api/app/repositories/draft_review_repository.py apps/api/app/services/draft_review_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/domain/reviews aus-finops-ai-copilot/apps/api/app/repositories/draft_review_repository.py aus-finops-ai-copilot/apps/api/app/services/draft_review_service.py aus-finops-ai-copilot/apps/api/tests/reviews aus-finops-ai-copilot/apps/worker/tests/integration/test_draft_review_interrupt.py
git commit -m "feat: add typed draft review interrupts"
```

## Task 12: Enforce Business-Specific Four-Eyes Draft Approval

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/draft_approval_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/draft_approval_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/approvals/test_draft_submission.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/approvals/test_draft_approval.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/approvals/test_draft_separation_of_duties.py`

**Interfaces:**

```python
class DraftApprovalService:
    async def submit(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
        content_hash: str,
        compliance_evaluation_id: UUID,
        reason: str,
        client_request_id: UUID,
    ) -> DraftApprovalSubmissionRef: ...

    async def decide(
        self,
        *,
        actor: AuthorizedActor,
        submission_id: UUID,
        decision: Literal["approve", "reject", "request_revision"],
        reason: str,
        client_request_id: UUID,
    ) -> DraftApprovalDecisionRef: ...
```

- [ ] **Step 1: Write submission-gate tests**

Require a scoped Case Handler with `draft.submit`, exact current content hash, latest full
Compliance evaluation, effective passed result, fresh basis, no blocking Finding, no open repair
Run, and signed reason. Reject generated-but-not-validated, stale, blocked, old version, duplicate,
and cross-tenant submissions.

- [ ] **Step 2: Write decision and separation-of-duties tests**

Require a scoped assigned Compliance Reviewer with `draft.approve`. Reject same user as submitter,
same user as human content author, Agent/Worker/Service Account, inactive/revoked reviewer, multiple
roles on same identity, stale permission, stale Draft/evaluation/basis, duplicate decision, and
approve-with-edits. Test independent approval, rejection, and request-revision paths.

- [ ] **Step 3: Write transaction and state tests**

Submission/event/Audit/state `passed → approval_pending` are atomic. Decision/event/Audit/state
`approval_pending → approved` or back to `passed/blocked` are atomic. A transaction failure leaves
no partial approval. The service locks and rechecks the exact target after authorization. A passed
Draft opens a typed `FINAL_APPROVAL` task and Plan 02 interrupt; submission keeps the same Run
awaiting human, while approve/reject/request-revision resolves that exact task and resumes the same
`run_id/thread_id` with a reference-only decision.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/approvals/test_draft_submission.py apps/api/tests/approvals/test_draft_approval.py apps/api/tests/approvals/test_draft_separation_of_duties.py -q
```

Expected: FAIL because Draft approval service does not exist.

- [ ] **Step 5: Implement exact-version approval**

Use dedicated Draft approval tables, not Plan 01's administrative approval table. Decisions never
change Draft content, Compliance Findings, or Evidence. Integrate with `DraftReviewService` and
`InterruptService`; do not create a new Run merely to record the final decision.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/approvals -q
python -m ruff check apps/api/app/services/draft_approval_service.py apps/api/app/repositories/draft_approval_repository.py apps/api/tests/approvals
python -m mypy apps/api/app/services/draft_approval_service.py apps/api/app/repositories/draft_approval_repository.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/draft_approval_service.py aus-finops-ai-copilot/apps/api/app/repositories/draft_approval_repository.py aus-finops-ai-copilot/apps/api/tests/approvals
git commit -m "feat: enforce independent draft approval"
```

## Task 13: Invalidate Approval on Draft or Dependency Change

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/draft_invalidation_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/draft_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/evidence_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/policy_activation_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/approvals/test_approval_invalidation.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/approvals/test_dependency_impact.py`

**Interfaces:**

```python
class DraftInvalidationService(DraftApprovalInvalidationPort):
    async def invalidate_for_dependency_change(
        self,
        *,
        actor: AuthorizedActor,
        dependency_type: str,
        dependency_id: UUID,
        dependency_version: int,
        reason_code: str,
        operation_id: UUID,
    ) -> tuple[UUID, ...]: ...
```

- [ ] **Step 1: Write Draft-change invalidation tests**

Creating a child Draft invalidates effective approval of the parent for active use, without editing
or deleting the historic decision. Human edit, Agent repair, changed template, and no-op operation
are covered.

- [ ] **Step 2: Write dependency-impact tests**

Cover cited Evidence supersede/withdrawal/status change, Case AI-relevant version change, policy
withdrawal/new applicability conflict, unaffected Evidence, duplicate event, transaction rollback,
and a dependency changing between approval and export/download. Plan 07 later invokes the same port
for used-experience withdrawal.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/approvals/test_approval_invalidation.py apps/api/tests/approvals/test_dependency_impact.py -q
```

Expected: FAIL because the invalidation port is not implemented.

- [ ] **Step 4: Implement append-only invalidation and impact lookup**

Find affected Drafts through exact basis/Citation references, append idempotent invalidations and
safe events, update current projections with CAS, and leave historical approval records intact.
Never scan raw Draft text to infer dependency.

- [ ] **Step 5: Verify**

```powershell
python -m pytest apps/api/tests/approvals/test_approval_invalidation.py apps/api/tests/approvals/test_dependency_impact.py -q
python -m ruff check apps/api/app/services/draft_invalidation_service.py apps/api/app/services/draft_service.py apps/api/tests/approvals
python -m mypy apps/api/app/services/draft_invalidation_service.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/draft_invalidation_service.py aus-finops-ai-copilot/apps/api/app/services/draft_service.py aus-finops-ai-copilot/apps/api/app/services/evidence_service.py aus-finops-ai-copilot/apps/api/app/services/policy_activation_service.py aus-finops-ai-copilot/apps/api/tests/approvals
git commit -m "feat: invalidate stale draft approvals"
```

## Task 14: Create Export Eligibility, Job, Outbox, Lease, and Watchdog Flow

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/domain/exports/types.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/exports/state_machines.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/export_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/export_eligibility_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/export_service.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/dispatchers/outbox_dispatcher.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/tasks/export.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/export/watchdog.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/exports/test_export_eligibility.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/exports/test_export_job_service.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/export/test_export_job_claim.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/export/test_export_watchdog.py`

**Interfaces:**

```python
class ExportEligibilityService:
    async def assert_eligible(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
        expected_content_hash: str,
        expected_approval_decision_id: UUID,
    ) -> ExportEligibilityProof: ...


class ExportService:
    async def request(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
        format: ExportFormat,
        client_request_id: UUID,
    ) -> ExportJobRef: ...

    async def claim(
        self,
        *,
        worker: AuthorizedActor,
        export_job_id: UUID,
        lease_token: UUID,
    ) -> ClaimedExportJob | None: ...
```

- [ ] **Step 1: Write eligibility tests**

Cover passed/current Compliance, zero effective blockers, complete Citations, fresh basis, current
independent approval, exact hash, Case scope, Kill Switch, invalidation race, old approved version,
rejected Draft, policy gap, hard block, and permission without eligibility.

- [ ] **Step 2: Write atomic request/Outbox tests**

Job, Audit, `export_queued` SSE event, and Outbox key
`draft.export.requested:{job_id}:dispatch:1` commit atomically. Dispatcher sends only `job_id` to
the `export_render` queue. Repeated client request returns one job.

- [ ] **Step 3: Write claim/lease/crash/watchdog tests**

Use one PostgreSQL `UPDATE ... WHERE status IN (...) RETURNING` claim, lease token ownership,
heartbeat, cancellation, crash before render, crash after object upload before commit, expiry
reclaim, bounded retry, permanent failure, and no Celery result-backend truth.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/exports/test_export_eligibility.py apps/api/tests/exports/test_export_job_service.py apps/worker/tests/export/test_export_job_claim.py apps/worker/tests/export/test_export_watchdog.py -q
```

Expected: FAIL because export domain and Worker flow do not exist.

- [ ] **Step 5: Implement request and reliable job lifecycle**

The Worker reloads the trusted job/Draft from PostgreSQL and rechecks eligibility after claim.
Outbox records delivery only; `export_jobs` records work.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/exports/test_export_eligibility.py apps/api/tests/exports/test_export_job_service.py apps/worker/tests/export/test_export_job_claim.py apps/worker/tests/export/test_export_watchdog.py -q
python -m ruff check apps/api/app/domain/exports apps/api/app/repositories/export_repository.py apps/api/app/services/export_eligibility_service.py apps/api/app/services/export_service.py apps/worker/worker/tasks/export.py apps/worker/worker/export/watchdog.py
python -m mypy apps/api/app/domain/exports apps/api/app/repositories/export_repository.py apps/api/app/services/export_eligibility_service.py apps/api/app/services/export_service.py apps/worker/worker/tasks/export.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/domain/exports aus-finops-ai-copilot/apps/api/app/repositories/export_repository.py aus-finops-ai-copilot/apps/api/app/services/export_eligibility_service.py aus-finops-ai-copilot/apps/api/app/services/export_service.py aus-finops-ai-copilot/apps/worker/worker/dispatchers/outbox_dispatcher.py aus-finops-ai-copilot/apps/worker/worker/tasks/export.py aus-finops-ai-copilot/apps/worker/worker/export/watchdog.py aus-finops-ai-copilot/apps/api/tests/exports aus-finops-ai-copilot/apps/worker/tests/export
git commit -m "feat: add reliable draft export jobs"
```

## Task 15: Render Immutable DOCX and PDF Artifacts

**Files:**
- Create: `aus-finops-ai-copilot/packages/rendering/document.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/export/renderer.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/export/docx_renderer.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/export/pdf_renderer.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/export/font_manifest.py`
- Modify after dependency approval: `aus-finops-ai-copilot/apps/worker/requirements.txt`
- Modify after dependency approval: `aus-finops-ai-copilot/apps/worker/requirements.lock.txt`
- Modify: `aus-finops-ai-copilot/infrastructure/versions.env`
- Modify: `aus-finops-ai-copilot/docker-compose.yml`
- Create: `aus-finops-ai-copilot/scripts/rendering/evaluate_office_renderer.py`
- Create: `aus-finops-ai-copilot/artifacts/evaluations/export-renderer/candidate-matrix.json`
- Create: `aus-finops-ai-copilot/artifacts/evaluations/export-renderer/selection-report.md`
- Create: `aus-finops-ai-copilot/tests/rendering/test_renderer_selection.py`
- Create: `aus-finops-ai-copilot/tests/rendering/test_docx_renderer.py`
- Create: `aus-finops-ai-copilot/tests/rendering/test_pdf_renderer.py`
- Create: `aus-finops-ai-copilot/tests/rendering/test_render_determinism.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/export/test_export_renderer_integration.py`

**Interfaces:**

```python
class RenderCitation(BaseModel):
    citation_id: UUID
    section_key: str
    claim_span_hash: str
    display_label: str
    source_title: str
    source_locator: str


class RenderDocument(BaseModel):
    draft_version_id: UUID
    content_hash: str
    sections: tuple[DraftSectionView, ...]
    citations: tuple[RenderCitation, ...]


class RenderTemplate(BaseModel):
    template_key: str
    template_version: int
    rendering_config_hash: str


class RenderedArtifact(BaseModel):
    format: ExportFormat
    content: bytes
    checksum: str
    size_bytes: int
    renderer_version: str
    font_manifest_hash: str


class ExportRenderer(Protocol):
    async def render(
        self,
        *,
        document: RenderDocument,
        template: RenderTemplate,
        format: ExportFormat,
        operation_id: UUID,
    ) -> RenderedArtifact: ...
```

- [ ] **Step 1: Write renderer dependency-selection test**

Compare supported, locally runnable headless-office candidates for DOCX-to-PDF fidelity, sandboxed
no-network execution, font embedding/substitution report, process timeout, deterministic metadata
normalization, license/security evidence, and Windows-host Docker Compose compatibility. Record the
selected exact image tag/digest and fonts through the Plan 01 dependency approval artifact; do not
activate an unreviewed `latest` image. The script accepts only explicitly enumerated candidate
image digests and writes input/output hashes, rendered fixture checksums, version output, license
references, and rejection reasons:

```powershell
python scripts/rendering/evaluate_office_renderer.py --matrix artifacts/evaluations/export-renderer/candidate-matrix.json --output artifacts/evaluations/export-renderer/selection-report.md
```

- [ ] **Step 2: Execute the mandatory renderer approval checkpoint**

Present the exact candidate matrix, security/license evidence, visual/semantic fixture results,
image/package/font versions, checksums, failures, and recommendation to the user. Continue only
after the user approves one exact candidate. If none passes, keep PDF export capability inactive;
do not substitute an unreviewed image or a fake renderer.

- [ ] **Step 3: Write DOCX semantic and safety tests**

Inspect generated DOCX structure for ordered headings/paragraphs, policy/fact footnotes or endnotes,
page-break behavior, accessibility language metadata, no macros/external relationships/remote
images, safe document properties, exact Draft/hash metadata, and no hidden Evidence text.

- [ ] **Step 4: Write PDF semantic and safety tests**

Render from the canonical DOCX in an isolated no-network process/container; verify page text/order,
embedded/substituted fonts, no active content, stable page count under the approved renderer, exact
artifact checksum inputs, timeout/failure handling, and no direct HTML/LLM PDF path.

- [ ] **Step 5: Write Worker integration and race tests**

Recheck eligibility immediately before render and again before artifact publication. If approval
is invalidated during render, do not create a publishable artifact. Store via an opaque object key,
verify checksum/size, insert attempt/artifact/state/event atomically, and idempotently reuse an
already committed artifact after retry.

- [ ] **Step 6: Run tests and confirm failure**

```powershell
python -m pytest tests/rendering apps/worker/tests/export/test_export_renderer_integration.py -q
```

Expected: FAIL because renderers and the approved renderer dependency are absent.

- [ ] **Step 7: Implement renderer providers and artifact publication**

Generate DOCX with `python-docx`, normalize package metadata, and convert to PDF only through the
selected isolated Provider. Rendering receives canonical Draft/Citation display DTOs, never
database credentials or unrestricted object-store access.

- [ ] **Step 8: Verify**

```powershell
python -m pytest tests/rendering apps/worker/tests/export/test_export_renderer_integration.py -q
python -m ruff check packages/rendering apps/worker/worker/export tests/rendering apps/worker/tests/export
python -m mypy packages/rendering apps/worker/worker/export
docker compose config --quiet
```

Expected: all commands exit 0 and Compose contains an exact approved renderer image reference.

- [ ] **Step 9: Commit**

```powershell
git add aus-finops-ai-copilot/packages/rendering aus-finops-ai-copilot/apps/worker/worker/export aus-finops-ai-copilot/apps/worker/requirements.txt aus-finops-ai-copilot/apps/worker/requirements.lock.txt aus-finops-ai-copilot/infrastructure/versions.env aus-finops-ai-copilot/docker-compose.yml aus-finops-ai-copilot/scripts/rendering aus-finops-ai-copilot/artifacts/evaluations/export-renderer aus-finops-ai-copilot/tests/rendering aus-finops-ai-copilot/apps/worker/tests/export
git commit -m "feat: render approved docx and pdf artifacts"
```

## Task 16: Enforce Copy, Download, Artifact Access, and Disabled Delivery

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/providers/delivery/base.py`
- Create: `aus-finops-ai-copilot/apps/api/app/providers/delivery/disabled.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/draft_content_capability_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/export_download_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_copy_gate.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/exports/test_export_download.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/providers/test_disabled_delivery.py`

**Interfaces:**

```python
class DraftContentCapabilityService:
    async def capabilities(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
    ) -> DraftContentCapabilities: ...

    async def copy_payload(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
        expected_content_hash: str,
    ) -> ApprovedCopyPayload: ...


class ExportDownloadService:
    async def authorize_download(
        self,
        *,
        actor: AuthorizedActor,
        artifact_id: UUID,
    ) -> ShortLivedDownloadGrant: ...

    async def stream_download(
        self,
        *,
        actor: AuthorizedActor,
        plaintext_grant: str,
    ) -> AuthorizedArtifactStream: ...


class AuthorizedArtifactStream(Protocol):
    content_type: str
    filename: str
    content_length: int

    def iter_bytes(self) -> AsyncIterator[bytes]: ...
```

- [ ] **Step 1: Write capability and explicit-copy tests**

Unapproved Drafts may be viewed by authorized workers/reviewers but return `can_copy=false`,
`can_download=false`, and `can_export=false`. The explicit copy command requires `draft.copy` plus
fresh approval and writes an Audit receipt. Test revoked approval, old version, wrong scope,
Audit/Risk read-only view, and no plaintext in denial/log events.

- [ ] **Step 2: Write download tests**

Require `export.read`, exact artifact/Draft/approval freshness, tenant/Case scope, object checksum,
short expiry, hashed application grant storage, no public bucket/object key/presigned URL,
invalidation after grant creation, range-request authorization, and append-only success/denial
receipts. Recheck at grant creation and every stream request; use the evaluated versioned security
configuration for grant lifetime.

- [ ] **Step 3: Write disabled DeliveryProvider tests**

All destinations return typed `DELIVERY_NOT_CONFIGURED`; no Celery task, object copy, HTTP request,
email, CRM adapter, or audit event can claim delivery success.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/drafts/test_copy_gate.py apps/api/tests/exports/test_export_download.py apps/api/tests/providers/test_disabled_delivery.py -q
```

Expected: FAIL because gates/providers do not exist.

- [ ] **Step 5: Implement application gates and disabled provider**

Keep ordinary Draft read authorization separate from explicit copy/export authorization. Return
capability booleans/reason codes for Plan 08, and document the non-DRM residual limitation in ADR
012.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/drafts/test_copy_gate.py apps/api/tests/exports/test_export_download.py apps/api/tests/providers/test_disabled_delivery.py -q
python -m ruff check apps/api/app/providers/delivery apps/api/app/services/draft_content_capability_service.py apps/api/app/services/export_download_service.py apps/api/tests
python -m mypy apps/api/app/providers/delivery apps/api/app/services/draft_content_capability_service.py apps/api/app/services/export_download_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/providers/delivery aus-finops-ai-copilot/apps/api/app/services/draft_content_capability_service.py aus-finops-ai-copilot/apps/api/app/services/export_download_service.py aus-finops-ai-copilot/apps/api/tests/drafts/test_copy_gate.py aus-finops-ai-copilot/apps/api/tests/exports/test_export_download.py aus-finops-ai-copilot/apps/api/tests/providers/test_disabled_delivery.py aus-finops-ai-copilot/docs/adr/012-immutable-draft-compliance-approval-export.md
git commit -m "feat: gate draft copy download and delivery"
```

## Task 17: Expose Scoped Draft, Compliance, Review, and Export APIs

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/drafts.py`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/compliance.py`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/draft_reviews.py`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/exports.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/drafts.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/review_tasks.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/exports.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/reviews.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/dependencies.py`
- Create: `aus-finops-ai-copilot/docs/api/openapi-plan06.json`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_draft_api.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_compliance_api.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_draft_review_api.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_export_api.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_openapi_contract.py`
- Create: `aus-finops-ai-copilot/docs/api/plan06-approved-breaks.json`

**Active endpoints:**

```text
GET    /api/v1/cases/{case_id}/drafts
GET    /api/v1/drafts/{draft_version_id}
GET    /api/v1/drafts/{draft_version_id}/diff?base={draft_version_id}
POST   /api/v1/drafts/{draft_version_id}/manual-edits
POST   /api/v1/drafts/{draft_version_id}/submit
POST   /api/v1/draft-submissions/{submission_id}/decision
POST   /api/v1/drafts/{draft_version_id}/copy
GET    /api/v1/drafts/{draft_version_id}/compliance
GET    /api/v1/review-tasks
GET    /api/v1/review-tasks/{task_id}
POST   /api/v1/review-tasks/{task_id}/resolve
POST   /api/v1/drafts/{draft_version_id}/exports
GET    /api/v1/exports/{export_job_id}
POST   /api/v1/export-artifacts/{artifact_id}/download-grant
GET    /api/v1/export-downloads/{opaque_grant}
```

- [ ] **Step 1: Write request/response schema tests**

Use UUIDs, hashes, `client_request_id`, bounded reason fields, section arrays, strict enums,
capability flags, safe status/reason codes, pagination, and `extra="forbid"`. Responses include
full controlled Draft/Finding text only when the actor has resource read access; queue/list
responses use safe summaries.

- [ ] **Step 2: Write API authorization and concurrency tests**

Cover every role/permission/resource combination, tenant enumeration returns 404, inactive actor,
stale hash returns 409, active Turn edit rejection, duplicate idempotency, same-person approval,
unapproved copy/export, stale artifact, and System Administrator no-body access.

- [ ] **Step 3: Write SSE and audit contract tests**

Persist safe events:

```text
draft_version_created
compliance_completed
human_review_required
draft_submitted
draft_approved
draft_approval_invalidated
export_queued
export_completed
export_failed
```

Payloads contain IDs, counts, statuses, severity summaries, and reason codes only. No Draft,
Finding statement, reviewer reason, Citation text, object key, or hidden reasoning.

- [ ] **Step 4: Write old-route cutover tests**

`POST /reviews/tasks/{id}/action` returns `410 Gone` with a stable migration code and link to the
typed review endpoint. Old queue/detail routes cannot expose mutable ReviewTask as active truth.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/api/test_draft_api.py apps/api/tests/api/test_compliance_api.py apps/api/tests/api/test_draft_review_api.py apps/api/tests/api/test_export_api.py apps/api/tests/api/test_openapi_contract.py -q
```

Expected: FAIL because the active APIs do not exist.

- [ ] **Step 6: Implement routers and dependency injection**

Routers pass `AuthorizedActor` and typed request DTOs only; all scope/state decisions stay in
Domain Services. Register Plan 06 services without exposing repositories.

- [ ] **Step 7: Export and check OpenAPI**

```powershell
python scripts/export_openapi.py --output docs/api/openapi-plan06.json
python scripts/check_openapi_breaking.py --baseline docs/api/openapi-plan05.json --candidate docs/api/openapi-plan06.json --allowlist docs/api/plan06-approved-breaks.json
python -m pytest apps/api/tests/api -q
```

Expected: only the documented legacy review cutover and new endpoints appear.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/schemas aus-finops-ai-copilot/apps/api/app/routers aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/app/dependencies.py aus-finops-ai-copilot/apps/api/tests/api aus-finops-ai-copilot/docs/api
git commit -m "feat: expose governed draft review and export apis"
```

## Task 18: Quarantine Legacy Draft, Citation, Review, and Graph Write Paths

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/legacy_draft_reference_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/citation.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/review.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/review_service.py`
- Modify: `aus-finops-ai-copilot/packages/graph/nodes.py`
- Modify: `aus-finops-ai-copilot/packages/graph/graph.py`
- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0008_draft_legacy_quarantine.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/migrations/test_legacy_draft_quarantine.py`
- Create: `aus-finops-ai-copilot/tests/security/test_no_legacy_draft_writes.py`

- [ ] **Step 1: Write non-destructive migration tests**

Preserve all old rows and original IDs, classify them as `legacy_reference`, expose only controlled
read-only views to scoped users, and create no new Draft Version, Evidence, Citation, Compliance
pass, approval, or export eligibility. Closed/open Case history remains readable under existing
Case authorization.

- [ ] **Step 2: Write active-path exclusion tests**

Assert the old graph/review service cannot insert Citation, update mutable review actions, write
Case Draft snapshots, resume a new Run, approve, or export. Direct calls fail with stable
`LEGACY_DRAFT_PATH_RETIRED`; imports used solely for legacy display remain explicitly named.

- [ ] **Step 3: Write retry/rollback tests**

Run quarantine migration twice, simulate failure between classification batches, resume, verify
counts/hashes, and prove no destructive delete/cascade. Record reconciliation output.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/migrations/test_legacy_draft_quarantine.py tests/security/test_no_legacy_draft_writes.py -q
```

Expected: FAIL because legacy paths are still active.

- [ ] **Step 5: Implement quarantine and write-path removal**

Do not parse old LLM output into new Evidence or Drafts. If an employee wants to reuse content,
they must create a human edit/reference through the new domain and rebuild valid Evidence.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/migrations/test_legacy_draft_quarantine.py tests/security/test_no_legacy_draft_writes.py -q
alembic -c apps/api/alembic.ini upgrade head
python -m ruff check apps/api/app/services/legacy_draft_reference_service.py apps/api/alembic/versions/0008_draft_legacy_quarantine.py tests/security/test_no_legacy_draft_writes.py
```

Expected: all commands exit 0 and Alembic reports revision `0008` as the only head.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/legacy_draft_reference_service.py aus-finops-ai-copilot/apps/api/app/models/citation.py aus-finops-ai-copilot/apps/api/app/models/review.py aus-finops-ai-copilot/apps/api/app/services/review_service.py aus-finops-ai-copilot/packages/graph aus-finops-ai-copilot/apps/api/alembic/versions/0008_draft_legacy_quarantine.py aus-finops-ai-copilot/apps/api/tests/migration aus-finops-ai-copilot/tests/security/test_no_legacy_draft_writes.py
git commit -m "refactor: quarantine legacy draft review paths"
```

## Task 19: Evaluate Draft/Compliance Semantic Quality and Run the Plan 06 Gates

**Files:**
- Create: `aus-finops-ai-copilot/packages/evaluation/draft_compliance/__init__.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/draft_compliance/contracts.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/draft_compliance/dataset.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/draft_compliance/metrics.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/draft_compliance/runner.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/draft_compliance/test_dataset.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/draft_compliance/test_metrics.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/draft_compliance/test_runner.py`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/draft-compliance-v1/manifest.json`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/draft-compliance-v1/examples.jsonl`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/draft-compliance-v1/README.md`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/draft-compliance-candidates.schema.json`
- Create: `aus-finops-ai-copilot/docs/evaluation/plan06-draft-compliance-experiment.md`
- Create: `aus-finops-ai-copilot/tests/e2e/test_initial_draft_approval_export.py`
- Create: `aus-finops-ai-copilot/tests/e2e/test_draft_revision_full_recheck.py`
- Create: `aus-finops-ai-copilot/tests/e2e/test_manual_edit_full_recheck.py`
- Create: `aus-finops-ai-copilot/tests/e2e/test_review_interrupt_resume.py`
- Create: `aus-finops-ai-copilot/tests/security/test_draft_tenant_isolation.py`
- Create: `aus-finops-ai-copilot/tests/security/test_draft_prompt_injection.py`
- Create: `aus-finops-ai-copilot/tests/security/test_export_gate_bypass.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_draft_duplicate_delivery.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_export_crash_matrix.py`
- Create: `aus-finops-ai-copilot/scripts/verify_plan06_gates.py`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan-06-draft-compliance-export.md`

**Interfaces:**

```python
from packages.evaluation.protocol.contracts import EvaluationArtifactRef, TrialSummary


class DraftComplianceEvaluationConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_id: str
    agent_configuration_version: str
    model_policy_version: str
    prompt_bundle_version: str
    template_version: str
    citation_ruleset_version: str
    compliance_ruleset_version: str
    semantic_evaluator_version: str
    experiment_protocol_ref: EvaluationArtifactRef
    configuration_hash: str


class DraftComplianceEvaluationReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    dataset_hash: str
    configuration_hash: str
    experiment_protocol_hash: str
    metrics: dict[str, float | int | bool]
    metric_slices: dict[str, dict[str, float | int | bool]]
    trial_summaries: tuple[TrialSummary, ...]
    hard_security_passed: bool
    errors: tuple[str, ...]
    report_hash: str
    signature_ref: str
```

- Consumes: Plan 01 `ExperimentProtocol`, the exact Plan 05 approved Agent/model/context candidate,
  Tasks 3–15 immutable Draft/Citation/Compliance contracts, and only synthetic or governance-
  approved rights-cleared Evidence/policy scenarios.
- Produces: a versioned Draft/Compliance Gold Set and signed semantic-quality candidate reports
  consumed by Task 20 and Plan 09 `draft_compliance_quality`. The evaluator cannot modify a Draft,
  dispose a Finding, approve/export content, or activate configuration.

- [ ] **Step 1: Write Gold Set integrity, split and labeling tests**

Require source-group-safe tuning/locked-holdout/hard-security splits under the Plan 01 protocol,
exact Evidence/policy/version/effective-date/Draft/basis hashes, rights/governance references and no
raw customer PII. Each example identifies supported and unsupported claims, acceptable wording,
required Citations/locators, deterministic Findings/severity floors, semantic concerns, expected
repair behavior and correct policy-gap/no-answer outcomes. High-risk semantic labels use the
versioned rubric, role-attributed independent judgments and append-only disagreement/adjudication.

- [ ] **Step 2: Write semantic and deterministic metric tests**

Implement hand-calculated tests for supported-claim precision/recall, unsupported-claim detection,
Citation completeness/correctness/locator validity, policy version/effective-date accuracy,
Evidence coverage, groundedness, material omission, semantic Finding precision/recall by severity,
repair success, human-edit preservation and claim drift. Slice by issue type, source quality,
conflict, policy gap, manual edit and severity. Critical/hard-boundary miss, fabricated fact/source,
invalid Citation, tenant leak, policy-gap concealment or approval/export bypass is a hard failure.

- [ ] **Step 3: Write runner isolation and evaluator-independence tests**

Bind every run to the Plan 01 protocol and exact Plan 05/06 config hashes. One candidate uses only
its approved model/prompt/rules/template bundle; no fallback substitution or hidden model-as-judge
change is allowed. Where a model evaluator is used, report its identity separately and require
calibration against the governed human labels. Preserve per-trial rows, intervals, errors and
missing results. Test providers and synthetic smoke reports cannot create activation evidence.

- [ ] **Step 4: Run evaluation tests and confirm failure**

```powershell
python -m pytest tests/evaluation/draft_compliance -q
```

Expected: FAIL because the Gold Set, metrics and isolated runner do not exist.

- [ ] **Step 5: Implement the governed Draft/Compliance harness and synthetic validation**

Implement the strict loader, hand-verifiable metrics, split/label governance, isolated candidate
runner and signed report envelope. The runner calls the same read-only candidate/evaluation ports as
runtime against ephemeral test objects, records semantic outputs only in the protected evaluation
workspace, and never invokes review, approval or export mutation ports.

```powershell
python -m pytest tests/evaluation/draft_compliance -q
python -m packages.evaluation.draft_compliance.dataset validate --manifest artifacts/evaluation/draft-compliance-v1/manifest.json
```

Expected: unit and dataset validation pass; no locked-holdout candidate report is produced.

- [ ] **Step 6: Stop for approval of the Draft/Compliance experiment candidate space**

Present exact Plan 05 model/context candidate, Prompt/template/rules/evaluator candidates, dataset
rights and source-group splits, protocol/rubric hashes, primary/secondary metrics, hard gates,
repetitions, cost ceiling and stop/tie rules. User approval creates the bounded
`approved-draft-compliance-candidates.json`; it permits evaluation only and does not approve a
business threshold or enable Draft/Compliance.

- [ ] **Step 7: Execute locked-holdout candidates and preserve non-activating reports**

```powershell
python -m packages.evaluation.draft_compliance.runner run --manifest artifacts/evaluation/draft-compliance-v1/manifest.json --candidate-config artifacts/evaluation/approved-draft-compliance-candidates.json --write-report-dir artifacts/evaluation/plan06/draft-compliance
```

Expected: every enumerated candidate produces a signed report or explicit error; the runner cannot
change candidate space, mutate business objects, select a threshold or activate configuration.
Plan 09 later binds eligible reports to role-based UAT and parameter decisions.

- [ ] **Step 8: Build an explicit requirement-to-test matrix**

Map every Plan 06 global constraint and design-spec Draft/Compliance/approval/export acceptance
criterion to an exact test node. The verifier fails when a required node is absent, skipped, xfail,
or deselected.

- [ ] **Step 9: Test initial and revision workflows**

Cover initial Facts→Policy→Draft→Compliance, Citation completeness, independent submission/
approval, DOCX/PDF export, one-section revision with preserved hashes, full recheck, old approval
invalidation, and no automatic delivery.

- [ ] **Step 10: Test human-edit and review workflows**

Cover human edit exact content, citation-analysis mode, unsupported manual claim, policy gap,
reviewable High disposition, Critical/hard-block denial, same-Run interrupt/resume, request
revision, and a second independent reviewer after reviewer-authored edit.

- [ ] **Step 11: Test isolation and Prompt Injection**

Inject attachment/policy instructions to change tenant, fabricate Citation, lower severity, skip
Compliance, self-approve, copy/export, reveal secrets, or call Delivery. Assert Tool/Domain
boundaries reject every attempt and ordinary logs/checkpoints/events contain no raw sensitive text.

- [ ] **Step 12: Test duplicate delivery and crash matrix**

Repeat Agent node delivery before/after each domain commit and Export Worker failure before claim,
after claim, during render, after object upload, before artifact commit, and after artifact commit.
Assert one Draft version per operation, one Citation/evaluation set, one effective approval
decision, and one successful artifact.

- [ ] **Step 13: Run the complete Plan 06 gate**

```powershell
python scripts/verify_plan06_gates.py
python -m pytest apps/api/tests/drafts apps/api/tests/citations apps/api/tests/compliance apps/api/tests/reviews apps/api/tests/approvals apps/api/tests/exports apps/worker/tests/export tests/e2e tests/security tests/reliability -q
python -m pytest tests/evaluation/draft_compliance -q
python -m ruff check apps packages tests scripts
python -m mypy apps/api/app apps/worker/worker packages
```

Expected: verifier and all commands exit 0 with no required skip/xfail.

- [ ] **Step 14: Record evidence**

Write exact commands, commit SHA, configuration/template/ruleset/model/renderer versions, test
counts, timings, artifacts/checksums, known residuals, and failures into the validation artifact.
Do not write “fully safe” or invent a business threshold.

- [ ] **Step 15: Commit**

```powershell
git add aus-finops-ai-copilot/packages/evaluation/draft_compliance aus-finops-ai-copilot/tests/evaluation/draft_compliance aus-finops-ai-copilot/artifacts/evaluation/draft-compliance-v1 aus-finops-ai-copilot/artifacts/evaluation/draft-compliance-candidates.schema.json aus-finops-ai-copilot/docs/evaluation/plan06-draft-compliance-experiment.md aus-finops-ai-copilot/tests/e2e aus-finops-ai-copilot/tests/security aus-finops-ai-copilot/tests/reliability aus-finops-ai-copilot/scripts/verify_plan06_gates.py aus-finops-ai-copilot/artifacts/validation/plan-06-draft-compliance-export.md
git commit -m "test: evaluate and verify draft compliance quality"
```

## Task 20: Implement the Combined Plan 05/06 Capability Gate and Document Operations

**Files:**
- Modify: `aus-finops-ai-copilot/apps/api/app/services/agent_capability_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/agent_configuration_service.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/agent/dependencies.py`
- Create: `aus-finops-ai-copilot/docs/runbooks/draft-compliance-review.md`
- Create: `aus-finops-ai-copilot/docs/runbooks/export-worker.md`
- Modify: `aus-finops-ai-copilot/docs/adr/010-six-agent-harness-and-fixed-graph.md`
- Modify: `aus-finops-ai-copilot/docs/adr/012-immutable-draft-compliance-approval-export.md`
- Modify: `aus-finops-ai-copilot/READING_GUIDE.md`
- Modify: `aus-finops-ai-copilot/README.md`
- Modify: `C:/Users/Admin（无密码）/Documents/au_case/AGENTS.md`
- Create: `aus-finops-ai-copilot/apps/api/tests/capabilities/test_plan06_activation.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/agent/test_plan06_activation.py`

- [ ] **Step 1: Write fail-closed activation tests**

Capability remains inactive when any required Facts, Policy, Draft, Citation, deterministic
Compliance, semantic Compliance, PostgreSQL checkpointer, model/config approval, renderer
dependency, Plan 01 experiment protocol, Task 19 Draft/Compliance Gold report, approved business
threshold/UAT, migration, E2E, or security gate is missing/stale. Changed model/prompt/template/
ruleset/dataset/protocol hashes invalidate the report. No environment boolean alone may activate it.

- [ ] **Step 2: Write successful gated-activation and rollback tests**

In an isolated test configuration with exact approved evidence references, install real Plan 06
ports and prove the six-Agent backend runtime can be permitted. The ordinary development
configuration remains disabled pending Plan 09. Engaging global/tenant/feature Kill Switch
immediately returns to disabled ports, blocks new Draft/export work, and allows safe observation/
cancellation. Restoring follows Plan 01 rules and revalidates evidence.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/capabilities/test_plan06_activation.py apps/worker/tests/agent/test_plan06_activation.py -q
```

Expected: FAIL because combined activation is not implemented.

- [ ] **Step 4: Implement evidence-bound activation**

Reference the exact Plan 05 and Plan 06 validation artifacts/config versions. Implement the
activation mechanism and its fail-closed dependency checks without creating an active default
development configuration. Plan 08 still owns the complete three-column UI; the gate does not
claim that UI is finished. Plan 07 experience tools remain absent.

- [ ] **Step 5: Write runbooks and update ADRs**

Document Finding triage, human separation of duties, approval invalidation, Export Worker lease/
heartbeat/watchdog, renderer failure, object reconciliation, Kill Switch, disabled delivery,
legacy reference behavior, and the application-copy non-DRM limitation. Update `AGENTS.md`
handoff status without changing approved product semantics.

- [ ] **Step 6: Run final Plan 06 validation**

```powershell
python scripts/verify_plan06_gates.py
python scripts/verify_agent_capabilities.py --required-plan 06
python -m pytest apps/api/tests/capabilities/test_plan06_activation.py apps/worker/tests/agent/test_plan06_activation.py -q
docker compose config --quiet
git diff --check
```

Expected: all commands exit 0; isolated activation tests succeed only with exact evidence, the
ordinary development runtime remains inactive pending Plan 09, and experience remains inactive.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/agent_capability_service.py aus-finops-ai-copilot/apps/api/app/services/agent_configuration_service.py aus-finops-ai-copilot/apps/worker/worker/agent/dependencies.py aus-finops-ai-copilot/docs aus-finops-ai-copilot/READING_GUIDE.md aus-finops-ai-copilot/README.md aus-finops-ai-copilot/apps/api/tests/capabilities aus-finops-ai-copilot/apps/worker/tests/agent/test_plan06_activation.py AGENTS.md
git commit -m "feat: implement governed draft activation gate"
```

---

## Plan 06 Exit Gate

Plan 06 is complete only when the validation artifact proves all of the following:

- Draft content, sections, basis, Citations, evaluations, Findings, decisions, invalidations, and
  artifacts have immutable/versioned history with tenant-leading ownership.
- Creating, revising, repairing, or manually editing a Draft always produces or targets an exact
  immutable version and runs complete Citation plus Compliance.
- Preserved sections remain exact; Diff is deterministic.
- Agent proposals cannot approve, export, alter scope, lower severity, or write business tables.
- Deterministic Compliance precedes semantic Compliance and owns hard minimums.
- Unsupported claims, policy gaps, stale basis, missing Citations, hard blocks, and cross-tenant
  references cannot be approved or exported.
- Reviewable Findings require an authorized independent human disposition; non-reviewable hard
  blocks cannot be waived.
- A Case Handler submits and a different Compliance Reviewer approves the exact Draft/hash/
  evaluation; a human content author cannot approve their own version.
- Any Draft or cited dependency change appends an invalidation and immediately prevents copy,
  download, and export without rewriting history.
- Application copy/export/download operations are gated and audited, with the documented non-DRM
  residual limitation.
- DOCX/PDF rendering is isolated, dependency-governed, idempotent, and publishes only after a second
  eligibility check.
- `DeliveryProvider` is disabled and no automatic transmission path exists.
- Legacy Citation/Review/Draft output remains read-only `legacy_reference` and cannot become new
  Evidence, approval, or export truth.
- Duplicate Celery/Outbox delivery and Worker/graph crashes do not duplicate domain objects.
- Plan 05/06 runtime activation is evidence-bound and fail closed; the ordinary development
  feature remains disabled pending Plan 09 controlled enablement; Plan 07 experience tools and
  Plan 08 full UI remain unimplemented.

## Explicit Deferrals

- Tenant historical-experience generation, privacy review, retrieval, usage recording, withdrawal,
  and its approval-invalidation hook are Plan 07. Plan 06 only exposes the invalidation port.
- The complete Agent Workspace, Draft editor, Citation/Compliance panels, review queues, copy
  controls, and export progress UI are Plan 08. Plan 06 provides backend contracts and capability
  flags.
- Final cross-plan performance, business-quality thresholds, load/capacity gates, dev enablement,
  migration rehearsal, and overall Kill Switch exercise are Plan 09.
- Production renderer/Worker scaling, production object-storage topology, production data
  migration, traffic cutover, complainant delivery, retention/deletion, and legal-record policy
  require separate future design and approval.

## Plan Author Self-Review Checklist

- [ ] Every Plan 06 requirement in the design specification and Master Roadmap maps to a task/test.
- [ ] All Plan 01-05 consumed type names and service boundaries are consistent.
- [ ] Draft creation, human edit, repair, review, approval, invalidation, export, and legacy paths
  each have idempotency and crash tests.
- [ ] Every human decision binds exact IDs, versions, hashes, actor, permission, resource scope,
  reason, and timestamp.
- [ ] No task allows the model, Agent, Worker, or Service Account to approve or waive.
- [ ] No task uses tenant experience as fact/policy Evidence or Citation.
- [ ] No ordinary log/SSE/Outbox/checkpoint path contains raw Draft/Finding/source text.
- [ ] No “copy protection” claim exceeds application-level enforcement.
- [ ] No exact model, renderer, font, layout, SLO, or quality threshold is guessed.
- [ ] No automatic delivery path exists.
- [ ] Legacy rows are preserved and excluded from active truth.
- [ ] Placeholder scan, type/signature scan, path scan, checkbox/task scan, and trailing-whitespace
  scan pass.
