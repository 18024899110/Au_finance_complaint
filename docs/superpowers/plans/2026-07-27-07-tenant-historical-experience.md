# Tenant-Deidentified Historical Experience Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

Repository collaboration rules override the recommendation above: do not use subagents unless the
user explicitly approves them. Do not begin execution until the user has approved this plan, all
nine plans, and the final cross-plan review.

**Goal:** Build a tenant-isolated, structured, deidentified, independently reviewed, retractable
Historical Case Experience subsystem that Q&A and Draft can consult as non-authoritative internal
experience without exposing original Cases or contaminating Evidence, policy, Citations, or Drafts.

**Architecture:** A formally closed and otherwise eligible Case schedules a delayed candidate job.
Background processing captures a minimized immutable source snapshot, applies multi-layer local
identifier detection, deterministic transformation, temporary Case-local pseudonyms, adaptive
quasi-identifier generalization, residual/re-identification and semantic-fidelity checks, then
deletes the pseudonym map before human review. A Compliance Reviewer approves privacy, a different
Knowledge Manager approves knowledge publication, and the Experience Service creates authoritative
PostgreSQL chunks plus `search_index_jobs`/Outbox atomically; the dedicated Milvus Worker writes the
`tenant_experience_chunks` retrieval projection and activates only after Strong readback and
reconciliation. Tool Gateway exposes retrieval only to Q&A/Draft, records exact usage, and labels
all context `NON_AUTHORITATIVE_TENANT_EXPERIENCE`.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 async, Alembic, PostgreSQL 16,
Plan 01 RBAC/Audit/Configuration/Kill Switch, Plan 02 Outbox/Worker/lease/runtime, Plan 03 source
and Evidence contracts, Plan 04 Milvus Hybrid Retrieval/Alias administration, Plan 05 Harness/Tool
Gateway/Context Builder, Plan 06 Draft approval invalidation, Celery/Redis, application KMS-backed
envelope encryption, local deterministic recognizers plus an evaluated local NER/Presidio-style
Provider, approved Model Gateway for already-masked semantic transformation/checking, pytest,
Ruff, mypy, and Docker Compose.

## Global Constraints

- Run Python, Alembic, Docker, npm, and test commands from `aus-finops-ai-copilot/` unless a task
  explicitly says otherwise. Run Git commands whose pathspec starts with `aus-finops-ai-copilot/`
  from the workspace root; switch directories explicitly instead of relying on an implicit cwd.
- The design specification, ADR 004, ADR 005, and `AGENTS.md` are Source of Truth. Existing
  `historical_case` code is legacy migration evidence only.
- The business term is “deidentified historical case experience record”; `ExperienceVersion` is an
  immutable structured record, not a ZIP/package, raw Case copy, full Draft, Evidence Item,
  policy, model-training sample, or LangGraph Store memory.
- Only same-tenant use is allowed. Cross-tenant search, aggregation, benchmarks, sharing, stable
  pseudonyms, customer linkage, and model training are prohibited.
- Only formally `closed` Cases with a final Draft that passed full Citation/Compliance and has a
  current independent human approval can become candidates.
- Closing a Case schedules a delayed candidate job with `available_at`; it does not inline privacy
  processing. The exact delay is selected from evaluated 7/14/30-day candidates and approved as
  versioned tenant configuration. No approved delay means candidate generation remains inactive.
- Case inactivity is never treated as closure. Reopen, appeal, changed outcome, reinvestigation,
  Legal Hold, quarantine, or exclusion before/during processing cancels or suspends eligibility.
- Candidate source input is minimized to structured Case fields, verified Evidence, final outcome,
  final approved Draft references/necessary sections, Compliance results, and historical policy
  version references. Raw attachments, raw messages, full Draft, and old LLM output are not given
  to the generator or placed in the experience record.
- The approved privacy pipeline is multi-layer: deterministic Australian identifier recognizers,
  evaluated local NER, constrained structured transformation, independent residual scan,
  re-identification assessment, semantic-fidelity checks, and one consolidated human privacy review
  per immutable candidate version. Regex or LLM alone cannot approve a version.
- Raw PII is not sent to an unapproved external model. Deterministic/local detectors mask direct
  identifiers first; any semantic Model Gateway call receives the masked minimized projection and
  exact approved data-handling policy.
- Privacy processors have no business-table write authority, Agent tools, arbitrary SQL, arbitrary
  filesystem or arbitrary HTTP access; their outputs are untrusted proposals committed only by the
  Experience Service. Runtime internet browsing remains disabled.
- Quasi-identifiers use policy-aware adaptive generalization. Default precision is lowered; exact
  business meaning is represented as relative time, generalized band, regulatory category, or
  threshold relationship. A rare combination that cannot be made safe without destroying meaning
  is excluded.
- Case-local pseudonym mappings are encrypted and isolated during one automated sanitization
  operation only. After the immutable sanitized candidate, residual scan, re-identification check,
  and fidelity check complete, the mapping is securely deleted before human review. Correction
  creates a new Experience Version and a new temporary mapping.
- Direct identifiers never enter published content, PostgreSQL authoritative experience chunks,
  Milvus, ordinary logs, Audit summaries, SSE, Outbox, Celery arguments, checkpoints, URLs,
  notifications, evaluation reports, or metrics labels.
- High and Critical re-identification risk are non-reviewable hard exclusions. Critical direct
  leakage immediately blocks, deletes temporary artifacts, and emits a redacted security audit.
  Low/Medium still require the normal Compliance Reviewer privacy decision.
- Published versions use event-triggered plus periodic privacy rescanning. Exact cadence is selected
  from evaluated 30/90/180-day candidates and approved as versioned configuration. Overdue,
  incomplete, High/Critical, or Critical-rule-change cases stop retrieval fail closed.
- Data retention/expiry and tenant default quota are not guessed. Governance, regulatory analysis,
  capacity tests and business UAT define candidate policies and an approved version; Legal Hold
  always overrides ordinary deletion, and absence of an approved retention policy blocks automated
  purge rather than inventing one.
- Normal content or sanitization changes create a new immutable Experience Version and invalidate
  all prior privacy/knowledge approvals. No reviewer edits a candidate in place.
- `HistoricalCaseExperienceService` is the only public deterministic command/query façade for this
  domain. Candidate, snapshot, sanitization, review, retrieval, usage, governance and configuration
  services named below are internal collaborators; routers, Workers and Tool Gateway enter through
  the façade, and no collaborator bypasses its scope/state/CAS/Audit/Outbox policies.
- Privacy review requires a human Compliance Reviewer authorized for the source Case. Knowledge
  review requires a different human Knowledge Manager who sees only the sanitized version and
  privacy conclusion. Agents, Workers, Service Accounts, and one person with multiple roles cannot
  satisfy both stages.
- Emergency suspend/withdraw can be performed immediately by an authorized Compliance Reviewer or
  Knowledge Manager. Republish requires a new version and the full privacy/knowledge/index process.
  A withdrawn version never returns to service.
- Experience publication is separate from Milvus Collection Alias activation. Initial/rebuilt
  `tenant_experience_chunks` Alias still requires two different authorized Knowledge Managers under
  Plan 04; a Service Account performs only the approved technical switch.
- PostgreSQL stores all business truth, authoritative chunks, approvals, usage, index jobs, and
  Outbox. Milvus stores only a rebuildable search projection; it contains no original Case ID,
  customer ID, source relation, raw PII, or pseudonym map.
- Knowledge publication approval, transition to `indexing_pending`, authoritative chunks,
  `search_index_jobs`, and Outbox are created in one SQL transaction. Dispatcher sends only
  `job_id`; Milvus Worker uses deterministic IDs, upsert,
  lease, heartbeat, Strong readback, and source-level reconciliation. The index-work idempotency
  key includes `experience_id + version_id + operation + processing_config_version`; deterministic
  entity IDs additionally bind the authoritative chunk ID.
- PostgreSQL validates every Milvus candidate for tenant, published/active status, version/hash,
  privacy/knowledge approval, exclusion, expiry, rescan, and withdrawal before hydration.
- Retrieval uses representative selection: similarity plus material differences, outcome/policy
  diversity, applicability limits, and correct no-answer behavior. Expected-outcome filtering such
  as “find successful compensation examples” is forbidden.
- Top-K, diversity, difference coverage, no-answer threshold, per-tenant capacity, latency, and cost
  are not guessed. Gold Set, privacy attack tests, load tests, and business UAT select a versioned
  configuration; the feature remains off without an approved report and the later Plan 09
  aggregate controlled-enablement decision.
- Capacity exhaustion never causes automatic eviction or quiet privacy relaxation. New candidates
  remain `capacity_deferred` until an authorized governance action withdraws/supersedes content or
  an approved quota version changes.
- Experience is non-authoritative. It never enters current Case Evidence, changes verification,
  satisfies fact/policy Citation, replaces current policy retrieval, determines an outcome alone,
  or appears as another customer's case/reference in external Draft/export content.
- Only Case Q&A and Draft receive the experience search tool. Compliance can read only experience
  versions actually returned/adopted in the current Run. Facts, Policy, Supervisor, UI clients, and
  ordinary APIs cannot perform free-form experience search.
- Current Case queries are generated by a server-side Experience Query Builder from controlled
  structured projections. Agents cannot pass raw complaint text, `tenant_id`, Case ID, customer
  identity, arbitrary filter syntax, expected result, collection, Top-K, or scope.
- Every returned/adopted/impacting experience version is recorded in `ExperienceUsage` without raw
  current-customer query text. Withdrawal/suspension invokes Plan 06's approval invalidation port
  for impacted Drafts and forces full Citation/Compliance before reapproval.
- Tenant experience is default-off. Two different System Administrators enable the exact feature
  configuration through Plan 01 four-eyes controls. A tenant Kill Switch stops new search and
  candidate work immediately; recovery rechecks all gates.
- First release does not expose a tenant-wide Case Handler experience browser. Plan 08 provides
  role-specific review/reference panels; Plan 07 provides backend contracts only.
- Legacy `historical_case` upload is retired. Old documents/chunks/embeddings/cache are
  `legacy_reference/quarantined`, excluded from every active retrieval path, never automatically
  converted, reprocessed, trusted, approved, or indexed in Milvus.
- Development uses synthetic and explicitly governance-approved test samples only. Production
  customer data is not copied into ordinary development. Production migration/topology/cutover
  remain separate future work.

## Confirmed Privacy and Retrieval Decisions

The user confirmed on 2026-07-30:

1. multi-layer hybrid privacy detection with consolidated human review;
2. policy-aware adaptive quasi-identifier generalization;
3. automated-operation-only temporary pseudonym maps deleted before human review;
4. event-triggered plus periodic privacy rescan, with cadence selected by evaluation/UAT;
5. High/Critical re-identification risk is non-reviewable and blocks publication;
6. delayed candidate generation after formal Case closure, with delay selected by data/UAT;
7. evaluation-driven representative retrieval with diversity, differences, correct no-answer, and
   tenant capacity governance.

No exact threshold or period is implied by choosing these mechanisms. The implementation tasks
create candidate experiments and mandatory approval checkpoints rather than silent defaults.

---

## Core Contracts

Create in `packages/schemas/experience.py` and
`apps/api/app/domain/historical_experience/types.py`:

```python
class ExperienceLifecycleStatus(StrEnum):
    CANDIDATE_GENERATION_PENDING = "candidate_generation_pending"
    SANITIZING = "sanitizing"
    PRIVACY_REVIEW_PENDING = "privacy_review_pending"
    KNOWLEDGE_REVIEW_PENDING = "knowledge_review_pending"
    INDEXING_PENDING = "indexing_pending"
    PUBLISHED = "published"
    GENERATION_FAILED = "generation_failed"
    PRIVACY_REJECTED = "privacy_rejected"
    KNOWLEDGE_REJECTED = "knowledge_rejected"
    INDEXING_FAILED = "indexing_failed"
    HIGH_RISK_EXCLUDED = "high_risk_excluded"
    CAPACITY_DEFERRED = "capacity_deferred"
    SUSPENDED = "suspended"
    WITHDRAWN = "withdrawn"
    SUPERSEDED = "superseded"
    EXPIRED = "expired"


class ExperienceApprovalStage(StrEnum):
    PRIVACY = "privacy"
    KNOWLEDGE = "knowledge"


class PrivacyRiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ExperienceAgentPurpose(StrEnum):
    CASE_QA = "case_qa"
    DRAFT = "draft"


class ExperienceUseMode(StrEnum):
    AUTO = "auto"
    DISABLED = "disabled"


class ExperienceVersionRef(BaseModel):
    experience_id: UUID
    version_id: UUID
    version_no: int
    content_hash: str
    lifecycle_status: ExperienceLifecycleStatus


class ExperienceSourceSnapshotRef(BaseModel):
    snapshot_id: UUID
    snapshot_hash: str
    source_case_version: int
    approved_draft_version_id: UUID
    draft_content_hash: str
    compliance_evaluation_id: UUID
    approval_decision_id: UUID


class PrivacyAssessmentRef(BaseModel):
    assessment_id: UUID
    version_id: UUID
    detector_bundle_hash: str
    generalization_policy_hash: str
    residual_scan_hash: str
    fidelity_result_hash: str
    risk_level: PrivacyRiskLevel
    publishable: bool


class CaseEligibilitySnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    tenant_id: UUID
    case_id: UUID
    case_version: int
    case_status: str
    final_outcome_code: str | None
    approved_draft_version_id: UUID | None
    approved_draft_content_hash: str | None
    compliance_evaluation_id: UUID | None
    compliance_passed: bool
    approval_current: bool
    has_reopen_or_appeal: bool
    has_reinvestigation: bool
    has_legal_hold: bool
    is_quarantined: bool
    is_excluded: bool


class TenantExperienceFeatureConfigRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    tenant_id: UUID
    config_version_id: UUID
    enabled: bool
    kill_switch_active: bool
    privacy_detector_policy_id: UUID | None
    generalization_policy_id: UUID | None
    reidentification_policy_id: UUID | None
    generation_config_id: UUID | None
    cooling_off_policy_id: UUID | None
    rescan_policy_id: UUID | None
    retention_policy_id: UUID | None
    retrieval_policy_id: UUID | None
    quota_policy_id: UUID | None
    four_eyes_approval_id: UUID | None


class ExperienceEligibilityDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    eligible: bool
    available_at: datetime | None
    lifecycle_status: ExperienceLifecycleStatus | None
    reason_codes: tuple[str, ...]
    bound_config_version_id: UUID | None


class ExperienceTransition(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    allowed: bool
    source: ExperienceLifecycleStatus
    target: ExperienceLifecycleStatus
    reason_code: str


class ExperienceCandidateJobRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    job_id: UUID
    tenant_id: UUID
    case_id: UUID
    case_version: int
    available_at: datetime
    status: str
    config_version_id: UUID


class ClaimedExperienceCandidateJob(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    job_id: UUID
    tenant_id: UUID
    lease_token: UUID
    lease_expires_at: datetime
    source_snapshot_required: bool
    attempt_no: int


class SourceSnapshotFreshness(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    current: bool
    reason_codes: tuple[str, ...]
    checked_at: datetime


class MinimizedExperienceInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot_id: UUID
    structured_case_categories: dict[str, str | tuple[str, ...]]
    verified_fact_statements: tuple[str, ...]
    final_outcome_category: str
    necessary_approved_draft_sections: tuple[str, ...]
    compliance_categories: tuple[str, ...]
    historical_policy_refs: tuple[str, ...]


class PrivacyDetectorPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    policy_version_id: UUID
    deterministic_ruleset_hash: str
    local_ner_bundle_hash: str
    hard_block_categories: tuple[str, ...]


class PrivacyFinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    finding_id: UUID
    category: str
    location_code: str
    severity: PrivacyRiskLevel
    hard_block: bool
    value_fingerprint: str


class PrivacyDetectionResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot_id: UUID
    masked_projection: dict[str, object]
    findings: tuple[PrivacyFinding, ...]
    detector_bundle_hash: str
    hard_blocked: bool


class GeneralizationPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    policy_version_id: UUID
    allowed_category_codes: tuple[str, ...]
    date_rules: dict[str, str]
    amount_rules: dict[str, str]
    location_rules: dict[str, str]
    age_rules: dict[str, str]
    rarity_rules: dict[str, str]


class GeneralizedExperienceInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot_id: UUID
    generalized_projection: dict[str, object]
    transformation_codes: tuple[str, ...]
    generalization_policy_hash: str


class SanitizedExperienceCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    version_id: UUID
    structured_content: dict[str, object]
    canonical_search_text: str
    content_hash: str
    source_snapshot_hash: str


class ReidentificationPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    policy_version_id: UUID
    attack_suite_version: str
    population_profile_version: str
    hard_block_levels: tuple[PrivacyRiskLevel, ...]


class ReidentificationAssessment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    assessment_id: UUID
    risk_level: PrivacyRiskLevel
    attack_reason_codes: tuple[str, ...]
    publishable: bool
    policy_hash: str


class FidelityAssessment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    assessment_id: UUID
    preserved_relationship_codes: tuple[str, ...]
    lost_relationship_codes: tuple[str, ...]
    introduced_claim_codes: tuple[str, ...]
    passed: bool
    policy_hash: str


class ExperiencePublicationRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    version_id: UUID
    knowledge_approval_id: UUID
    chunk_ids: tuple[UUID, ...]
    index_job_ids: tuple[UUID, ...]
    outbox_event_ids: tuple[UUID, ...]
    lifecycle_status: ExperienceLifecycleStatus


class ExperienceIndexItemRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    authoritative_chunk_id: UUID
    entity_id: str
    collection_family: Literal["tenant_experience_chunks"]
    physical_collection: str
    processing_config_version: str
    search_index_job_id: UUID
    reconciliation_id: UUID
    content_hash: str


class CurrentCaseExperienceProjection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    product_category: str
    issue_types: tuple[str, ...]
    generalized_fact_codes: tuple[str, ...]
    generalized_amount_bands: tuple[str, ...]
    relative_time_codes: tuple[str, ...]


class PrivacyReviewPackage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    version: ExperienceVersionRef
    sanitized_content: dict[str, object]
    transformation_codes: tuple[str, ...]
    finding_summaries: tuple[str, ...]
    privacy_assessment: PrivacyAssessmentRef
    fidelity_assessment: FidelityAssessment
    source_comparison_projection: dict[str, object]
    pseudonym_deletion_proof: str


class KnowledgeReviewPackage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    version: ExperienceVersionRef
    sanitized_content: dict[str, object]
    privacy_risk_level: PrivacyRiskLevel
    privacy_approval_id: UUID
    historical_policy_labels: tuple[str, ...]
    applicability_limits: tuple[str, ...]
    quality_check_codes: tuple[str, ...]


class ExperienceSearchRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    product_category: str
    issue_types: tuple[str, ...]
    generalized_fact_codes: tuple[str, ...]
    generalized_amount_bands: tuple[str, ...]
    relative_time_codes: tuple[str, ...]
    task_purpose: ExperienceAgentPurpose


class ExperienceSearchResultItem(BaseModel):
    version_id: UUID
    rank: int
    relevance_band: str
    similarity_summary: str
    material_difference_summary: str
    outcome_category: str
    historical_policy_context: tuple[str, ...]
    applicability_limits: tuple[str, ...]


class ExperienceSearchResult(BaseModel):
    retrieval_bundle_id: UUID
    usage_id: UUID
    result_items: tuple[ExperienceSearchResultItem, ...]
    no_applicable_experience: bool
    degraded: bool
    reason_codes: tuple[str, ...]
```

All reference DTOs are frozen and reject extra fields. Search results contain only sanitized
published projections and never include original Case/source IDs, customer identity, pseudonym
mapping, raw query, vector, internal score, object key, approval support material, or hidden
reasoning.

## Task 1: Freeze Experience Vocabulary, Permissions, Provider Contracts, and Legacy Gaps

**Files:**
- Create: `aus-finops-ai-copilot/packages/schemas/experience.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/historical_experience/types.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/historical_experience/commands.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/historical_experience/provider_contracts.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/historical_case_experience_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/security/permissions.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/security/policy.py`
- Modify: `aus-finops-ai-copilot/docs/adr/004-tenant-deidentified-historical-case-experience.md`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_contracts.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_experience_permissions.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_legacy_historical_case_gap.py`

**Interfaces:**

```python
class PrivacyDetector(Protocol):
    async def detect(
        self,
        *,
        minimized_input: MinimizedExperienceInput,
        policy: PrivacyDetectorPolicy,
    ) -> PrivacyDetectionResult: ...


class QuasiIdentifierGeneralizer(Protocol):
    def generalize(
        self,
        *,
        detected_input: PrivacyDetectionResult,
        policy: GeneralizationPolicy,
    ) -> GeneralizedExperienceInput: ...


class ReidentificationRiskAssessor(Protocol):
    async def assess(
        self,
        *,
        candidate: SanitizedExperienceCandidate,
        tenant_population_profile_ref: UUID,
        policy: ReidentificationPolicy,
    ) -> ReidentificationAssessment: ...
```

Add exact permissions:

```text
experience.privacy.read
experience.privacy.review
experience.knowledge.read
experience.knowledge.publish
experience.suspend
experience.withdraw
experience.audit.read
experience.feature.read
experience.feature.manage
experience.collection.activate
```

Compliance Reviewer receives privacy read/review only for assigned source Cases plus emergency
suspend/withdraw. Knowledge Manager receives sanitized knowledge read/publish, emergency
suspend/withdraw, and separately granted Collection activation; no source Case/body access.
System Administrator receives feature metadata/manage only; Case Handler receives no global
experience permission. Audit/Risk Reader is read-only under explicit grant. Agent access remains a
Tool Gateway allowlist, not a human permission.

- [ ] **Step 1: Write strict enum, DTO, and Provider contract tests**

Test frozen/forbid-extra models, complete lifecycle/stage/risk/purpose enums, no trusted scope in
processor proposals, no source Case/customer/raw-query/vector fields in search DTOs, and stable
canonical serialization.

- [ ] **Step 2: Write non-linear permission and content-projection tests**

Test all five roles, multi-role same-person separation, source-Case authorization, sanitized-only
Knowledge Manager projection, metadata-only System Administrator, Case Handler global-search
denial, service/Agent not human approver, and emergency-stop versus republish permissions.

- [ ] **Step 3: Write legacy gap assertions**

Prove old `historical_case` is a generic Document/Chunk/upload option, old retrieval accepts
caller-selected document types, no privacy/approval/version/usage state exists, and old graph can
consume generic chunks. Record exact files and behavior; do not mutate code in this step.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_contracts.py apps/api/tests/security/test_experience_permissions.py tests/migration/test_legacy_historical_case_gap.py -q
```

Expected: FAIL because the Experience domain does not exist.

- [ ] **Step 5: Implement contracts, permissions, and ADR update**

Record the seven confirmed user decisions, non-authoritative semantics, privacy hard blocks,
representative retrieval, and no numeric threshold inference. No permission wildcard or role rank.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_experience_contracts.py apps/api/tests/security/test_experience_permissions.py tests/migration/test_legacy_historical_case_gap.py -q
python -m ruff check packages/schemas/experience.py apps/api/app/domain/historical_experience apps/api/tests/experience apps/api/tests/security/test_experience_permissions.py
python -m mypy packages/schemas/experience.py apps/api/app/domain/historical_experience
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/packages/schemas/experience.py aus-finops-ai-copilot/apps/api/app/domain/historical_experience aus-finops-ai-copilot/apps/api/app/services/historical_case_experience_service.py aus-finops-ai-copilot/apps/api/app/security aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/apps/api/tests/security/test_experience_permissions.py aus-finops-ai-copilot/tests/migration/test_legacy_historical_case_gap.py aus-finops-ai-copilot/docs/adr/004-tenant-deidentified-historical-case-experience.md
git commit -m "feat: define tenant experience privacy contracts"
```

## Task 2: Add the Expand-Phase Experience, Privacy, Approval, Usage, and Job Schema

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/models/historical_experience.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/experience_privacy.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/experience_usage.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0009_tenant_historical_experience.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/migrations/test_plan07_schema.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/migrations/test_plan07_forward_only.py`

**Schema:**

- `historical_case_experiences`: stable logical identity, tenant, controlled opaque source relation,
  current/pending version refs, lifecycle projection version and timestamps.
- `experience_versions`: immutable experience/version number, source snapshot, structured sanitized
  content JSON, canonical content/search text hashes, generator/detector/generalization/fidelity
  config refs, parent/superseded version, created time.
- `experience_source_snapshots`: immutable controlled source Case/version, final Draft/hash,
  Compliance evaluation, approval decision, outcome and policy refs, snapshot hash; protected by
  source-Case authorization and never exposed to Agent/KM/System Admin.
- `experience_source_snapshot_items`: typed exact Case/Evidence/Draft/Compliance/policy references
  and hashes; no copied raw attachment/message.
- `experience_candidate_jobs`: source Case/version, `available_at`, status, eligibility config,
  cancel flag, lease/token/expiry/heartbeat/attempt/error, idempotency key and CAS version.
- `experience_candidate_attempts`: append-only attempt metadata without raw input/output.
- `experience_privacy_assessments`: immutable detector/generalization/residual/fidelity/re-ID
  config hashes, risk level, publishable conclusion, scan counts/categories and timestamp.
- `experience_privacy_findings`: immutable assessment, category, generalized location code,
  severity/risk/hard-block, detector/version and fingerprint; no original value.
- `experience_transform_summaries`: immutable transformation category/count/policy/rationale code;
  no original-to-replacement mapping.
- `experience_approvals`: append-only stage/version/hash/assessment, human actor/role/permission
  snapshot, decision, signed reason, controlled support artifact ref and timestamp.
- `experience_lifecycle_events`: append-only transition, reason, actor, operation and safe metadata.
- `experience_exclusions`: immutable source/version reason, risk/policy ref and timestamp.
- `experience_chunks`: immutable authoritative Parent/Child sanitized text, hashes, ordinal/locator,
  config versions and index visibility.
- `experience_index_items`: immutable authoritative Chunk, deterministic Milvus entity, logical
  Alias/physical Collection, processing config, search job, Strong proof/reconciliation and hash
  references; no source Case/customer relation.
- `experience_usage`: tenant/Case/Conversation/Turn/Run/Agent purpose, Retrieval Bundle,
  request fingerprint/signature, retrieval config, returned/adopted/impact state and timestamp; no
  raw query/current PII.
- `experience_usage_items`: usage/version/rank/relevance/difference/outcome/policy/limit refs.
- `experience_rescan_jobs`: published version, trigger type, due/available time, ruleset, operational
  lease/heartbeat/attempt/error/CAS state.
- `experience_rescan_assessments`: immutable rescan result and prior/new policy hashes.
- `tenant_experience_feature_configs`: immutable privacy/generalization/re-identification/generation/
  delay/rescan/retention/retrieval/quota refs, enabled/Kill Switch state and activation approval
  refs.
- isolated schema `privacy_ephemeral.experience_pseudonym_maps`: encrypted mapping payload,
  tenant/job/version binding, wrapped operation-specific DEK, expiry and CAS version.
- `experience_pseudonym_cleanup_receipts`: append-only map/job/operation IDs, deletion reason,
  ciphertext-deleted time, wrapped-key-destroyed time and non-sensitive proof hash; no mapping,
  ciphertext, source value or replacement value.

**Database enforcement:**

- tenant-leading composite ownership on every domain relation;
- one logical Experience per controlled source Case relation and one current/pending version;
- unique version number and content hash per Experience;
- one candidate job per source Case version/config and one rescan job per version/trigger/policy;
- source snapshot version/hash/approval consistency;
- one privacy and one knowledge terminal approval per exact immutable version/stage;
- privacy decision must precede knowledge decision; decision users must differ;
- human actor constraints and current permission are also rechecked by services;
- one active published version per Experience;
- legal lifecycle/lease field pairing and Watchdog indexes;
- append-only triggers on versions/snapshots/items/attempts/assessments/findings/transforms/
  approvals/events/exclusions/chunks/index items/usage/items/rescan results/pseudonym cleanup
  receipts;
- no cascade deletion from source Case to immutable experience/audit history;
- ephemeral mapping table denied to normal application/retrieval roles and excluded from logical
  replication and analytics. Each row has an operation-specific DEK; after finalization, destroying
  that wrapped key makes any backup ciphertext unrecoverable. Only the non-sensitive cryptographic
  deletion proof is retained outside the ciphertext row.

- [ ] **Step 1: Write migration shape, isolation, and constraint tests**

Cover every table/index/FK/trigger, tenant mismatch, duplicate version/job/approval, knowledge before
privacy, same-user dual review, two active versions, illegal lifecycle, lease mismatch, protected
source projection, and ordinary-role access denial to the ephemeral schema.

- [ ] **Step 2: Write forward-only and retry tests**

Upgrade a production-shaped `0008` database twice, inject a failure between table groups, resume,
prove no old Document/Chunk is converted, and verify immutable history prevents a destructive
downgrade. Record a forward-fix procedure.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/migrations/test_plan07_schema.py apps/api/tests/migrations/test_plan07_forward_only.py -q
```

Expected: FAIL because revision `0009` and models do not exist.

- [ ] **Step 4: Implement migration and least-privilege database grants**

Apply schema-level grants so only the sanitization runtime role can create/read/delete encrypted
pseudonym rows. Normal API, Agent, Milvus Worker, dispatcher, Audit reader, and Knowledge Manager
roles receive no access.

- [ ] **Step 5: Verify**

```powershell
python -m pytest apps/api/tests/migrations/test_plan07_schema.py apps/api/tests/migrations/test_plan07_forward_only.py -q
alembic -c apps/api/alembic.ini upgrade head
alembic -c apps/api/alembic.ini current
python -m ruff check apps/api/app/models apps/api/alembic/versions/0009_tenant_historical_experience.py
```

Expected: all tests pass and `0009` is the only Alembic head.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/models aus-finops-ai-copilot/apps/api/alembic/versions/0009_tenant_historical_experience.py aus-finops-ai-copilot/apps/api/tests/migrations
git commit -m "feat: add governed experience schema"
```

## Task 3: Implement Lifecycle, Eligibility, Cooling-Off, and Capacity Policies

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/domain/historical_experience/state_machines.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/historical_experience/eligibility.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/historical_experience/capacity.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_state_machine.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_eligibility.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_capacity.py`

**Interfaces:**

```python
def evaluate_experience_eligibility(
    *,
    case_snapshot: CaseEligibilitySnapshot,
    feature_config: TenantExperienceFeatureConfigRef,
    now: datetime,
) -> ExperienceEligibilityDecision: ...


def transition_experience(
    *,
    current: ExperienceLifecycleStatus,
    target: ExperienceLifecycleStatus,
    reason_code: str,
) -> ExperienceTransition: ...
```

- [ ] **Step 1: Write eligibility tests**

Require formal closed state, approved final Draft/hash, passed full Citation/Compliance, no stale
basis, no reopen/appeal/reinvestigation/litigation/Legal Hold/quarantine/exclusion, enabled feature,
approved cooling-off config, and capacity. Test every missing condition and no inactivity closure.

- [ ] **Step 2: Write lifecycle tests**

Cover the complete normal/exception graph, new version after rejection/change, one active published
version, old-version service until safe normal activation, immediate suspend on privacy/source
risk, withdrawn non-restorable, and no direct candidate-to-published transition.

- [ ] **Step 3: Write cooling-off and capacity tests**

Test `available_at`, reopened-before-due cancellation, due-time recheck, config version binding,
no Worker override, capacity-deferred with no auto-eviction, quota decrease, and governance
increase/withdrawal recovery.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_state_machine.py apps/api/tests/experience/test_experience_eligibility.py apps/api/tests/experience/test_experience_capacity.py -q
```

Expected: FAIL because policies do not exist.

- [ ] **Step 5: Implement pure deterministic policies**

Policies receive typed snapshots/config only and return reason-coded decisions. They do not query
databases, call models, or mutate state.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_experience_state_machine.py apps/api/tests/experience/test_experience_eligibility.py apps/api/tests/experience/test_experience_capacity.py -q
python -m ruff check apps/api/app/domain/historical_experience apps/api/tests/experience
python -m mypy apps/api/app/domain/historical_experience
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/domain/historical_experience aus-finops-ai-copilot/apps/api/tests/experience
git commit -m "feat: enforce experience eligibility lifecycle"
```

## Task 4: Schedule Candidates Reliably from Formal Case Closure

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/historical_experience_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/experience_candidate_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/case_service.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/dispatchers/outbox_dispatcher.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/tasks/historical_experience.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/experience/candidate_reconciler.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_candidate_scheduling.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_candidate_dispatch.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_candidate_reconciler.py`

**Interfaces:**

```python
class ExperienceCandidateService:
    async def schedule_after_case_closed(
        self,
        *,
        actor: AuthorizedActor,
        case_id: UUID,
        case_version: int,
        close_event_id: UUID,
        operation_id: UUID,
    ) -> ExperienceCandidateJobRef | None: ...

    async def claim_due_job(
        self,
        *,
        worker: AuthorizedActor,
        job_id: UUID,
        lease_token: UUID,
    ) -> ClaimedExperienceCandidateJob | None: ...
```

- [ ] **Step 1: Write atomic close/job/Outbox tests**

Formal close, Case event, Audit, delayed candidate job, safe SSE, and
`experience.candidate_requested` Outbox commit together. Outbox contains job ID only. Feature-off
records an eligibility receipt without a job; no Celery call occurs in the API transaction.

- [ ] **Step 2: Write claim, cancellation, duplicate, and crash tests**

Use atomic conditional `UPDATE ... RETURNING`, lease token/heartbeat, duplicate Outbox/Celery
delivery, reopen before/after claim, cancellation boundary, crash after domain commit, expiry
reclaim, bounded retry, and no Celery result truth.

- [ ] **Step 3: Write Reconciler tests**

Find closed Cases missing an eligibility receipt/job after Outbox/system failure, create at most one
with the original/config-derived wait, and never close a Case, shorten delay, bypass exclusions, or
requeue a terminal hard exclusion.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_candidate_scheduling.py apps/worker/tests/experience/test_candidate_dispatch.py apps/worker/tests/experience/test_candidate_reconciler.py -q
```

Expected: FAIL because scheduling services/tasks do not exist.

- [ ] **Step 5: Implement reliable scheduling and dispatch route**

Extend Plan 02's deterministic route registry with job-ID-only experience delivery. Worker reloads
trusted tenant/Case/config from PostgreSQL and rechecks eligibility at due time.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_candidate_scheduling.py apps/worker/tests/experience/test_candidate_dispatch.py apps/worker/tests/experience/test_candidate_reconciler.py -q
python -m ruff check apps/api/app/services/experience_candidate_service.py apps/worker/worker/tasks/historical_experience.py apps/worker/worker/experience/candidate_reconciler.py
python -m mypy apps/api/app/services/experience_candidate_service.py apps/worker/worker/tasks/historical_experience.py apps/worker/worker/experience/candidate_reconciler.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/repositories/historical_experience_repository.py aus-finops-ai-copilot/apps/api/app/services/experience_candidate_service.py aus-finops-ai-copilot/apps/api/app/services/case_service.py aus-finops-ai-copilot/apps/worker/worker/dispatchers/outbox_dispatcher.py aus-finops-ai-copilot/apps/worker/worker/tasks/historical_experience.py aus-finops-ai-copilot/apps/worker/worker/experience aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/apps/worker/tests/experience
git commit -m "feat: schedule delayed experience candidates"
```

## Task 5: Capture a Minimized Immutable Source Snapshot

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/experience_source_snapshot_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/historical_experience/minimization.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_source_snapshot.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_minimization.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_source_access.py`

**Interfaces:**

```python
class ExperienceSourceSnapshotService:
    async def capture(
        self,
        *,
        worker: AuthorizedActor,
        candidate_job_id: UUID,
        operation_id: UUID,
    ) -> ExperienceSourceSnapshotRef: ...

    async def assert_current(
        self,
        *,
        snapshot_id: UUID,
    ) -> SourceSnapshotFreshness: ...
```

- [ ] **Step 1: Write source authority and minimization tests**

Include only structured Case categories, current Evidence statements with explicit
confirmed/unconfirmed/disputed status, final outcome, necessary final approved Draft sections,
Compliance categories/dispositions, remedy category/generalized relationship and exact historical
policy refs. Exclude raw messages/attachments/full Draft, unverified old LLM output, unapproved
Drafts, hidden reasoning, and unrelated health, hardship, family, ethnicity, religion or other
sensitive fields.

- [ ] **Step 2: Write scope/access/freshness tests**

Test tenant/source Case/version/hash, final approval invalidation, Case reopen/change, Evidence
withdrawal, appeal/Hold, worker service identity, Compliance Reviewer assigned source access,
Knowledge Manager/System Admin/Agent denial, duplicate operation, and transaction rollback.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_source_snapshot.py apps/api/tests/experience/test_experience_minimization.py tests/security/test_experience_source_access.py -q
```

Expected: FAIL because snapshot/minimization services do not exist.

- [ ] **Step 4: Implement immutable references and minimized projection**

Persist exact source refs/hashes and the minimized controlled projection in protected business
storage. Ordinary logs/events contain counts and reason codes only.

- [ ] **Step 5: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_experience_source_snapshot.py apps/api/tests/experience/test_experience_minimization.py tests/security/test_experience_source_access.py -q
python -m ruff check apps/api/app/services/experience_source_snapshot_service.py apps/api/app/domain/historical_experience/minimization.py apps/api/tests/experience tests/security/test_experience_source_access.py
python -m mypy apps/api/app/services/experience_source_snapshot_service.py apps/api/app/domain/historical_experience/minimization.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/experience_source_snapshot_service.py aus-finops-ai-copilot/apps/api/app/domain/historical_experience/minimization.py aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/tests/security/test_experience_source_access.py
git commit -m "feat: capture minimized experience source snapshots"
```

## Task 6: Implement the Local Multi-Layer Direct-Identifier Detector

**Files:**
- Create: `aus-finops-ai-copilot/packages/privacy/__init__.py`
- Create: `aus-finops-ai-copilot/packages/privacy/australian_identifiers.py`
- Create: `aus-finops-ai-copilot/packages/privacy/ocr_normalization.py`
- Create: `aus-finops-ai-copilot/packages/privacy/local_ner.py`
- Create: `aus-finops-ai-copilot/packages/privacy/detector.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/experience/privacy_detection.py`
- Create: `aus-finops-ai-copilot/packages/privacy/tests/test_australian_identifiers.py`
- Create: `aus-finops-ai-copilot/packages/privacy/tests/test_ocr_normalization.py`
- Create: `aus-finops-ai-copilot/packages/privacy/tests/test_detector_ensemble.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_detector_redaction.py`

**Interfaces:**

```python
class AustralianIdentifierRecognizer:
    def detect(self, *, text: str, location_prefix: str) -> tuple[PrivacyFinding, ...]: ...


class LocalNerProvider(Protocol):
    async def detect_entities(self, *, masked_text: str) -> tuple[PrivacyFinding, ...]: ...


class HybridPrivacyDetector(PrivacyDetector):
    async def detect(
        self,
        *,
        minimized_input: MinimizedExperienceInput,
        policy: PrivacyDetectorPolicy,
    ) -> PrivacyDetectionResult: ...
```

The deterministic layer covers names where explicitly labelled, postal/email addresses, Australian
phone variants, TFN, Medicare, ABN/ACN when linked to a natural person, BSB/account/card numbers,
customer/member/complaint/Case/claim/transaction references, IP/device identifiers, dates of birth,
signatures, and OCR-confused forms. It emits location codes and one-way keyed fingerprints, never
the detected value.

- [ ] **Step 1: Add detector fixtures and failing tests**

Use synthetic Australian examples plus character-confusion, whitespace, punctuation and line-break
variants. Assert exact category/location, overlap merging, deterministic masking, no original value
in `repr`, exception, log, metric or serialized finding, and a hard block when a configured Critical
category remains unmasked.

- [ ] **Step 2: Add ensemble and trust-boundary tests**

Assert deterministic rules run before local NER, NER receives the locally masked projection,
conflicting spans use the more protective result, duplicate findings collapse by keyed fingerprint,
and detector proposals cannot add tenant/Case scope or mark themselves approved.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest packages/privacy/tests tests/security/test_experience_detector_redaction.py -q
```

Expected: FAIL because the privacy package and detector do not exist.

- [ ] **Step 4: Implement deterministic recognizers and local-NER adapter**

Normalize only for detection; preserve a location map to the controlled projection. Require an
approved, locally hosted NER bundle hash from configuration. If the bundle is absent, mismatched,
unhealthy, or unevaluated, fail closed and do not advance the candidate.

- [ ] **Step 5: Verify**

```powershell
python -m pytest packages/privacy/tests tests/security/test_experience_detector_redaction.py -q
python -m ruff check packages/privacy apps/worker/worker/experience/privacy_detection.py
python -m mypy packages/privacy apps/worker/worker/experience/privacy_detection.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/packages/privacy aus-finops-ai-copilot/apps/worker/worker/experience/privacy_detection.py aus-finops-ai-copilot/tests/security/test_experience_detector_redaction.py
git commit -m "feat: detect and mask experience identifiers locally"
```

## Task 7: Isolate and Cryptographically Delete Operation-Local Pseudonym Maps

**Files:**
- Create: `aus-finops-ai-copilot/apps/worker/worker/experience/pseudonym_map.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/experience/pseudonym_cleanup.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_pseudonym_map.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_pseudonym_cleanup.py`
- Create: `aus-finops-ai-copilot/tests/security/test_pseudonym_storage_isolation.py`
- Modify: `aus-finops-ai-copilot/docker-compose.yml`
- Modify: `aus-finops-ai-copilot/.env.example`

**Interfaces:**

```python
class EphemeralPseudonymMapService:
    async def create(
        self,
        *,
        tenant_id: UUID,
        candidate_job_id: UUID,
        operation_id: UUID,
        replacements: tuple[tuple[str, str], ...],
        expires_at: datetime,
    ) -> UUID: ...

    async def resolve_for_operation(
        self,
        *,
        map_id: UUID,
        operation_id: UUID,
    ) -> dict[str, str]: ...

    async def cryptographically_delete(
        self,
        *,
        map_id: UUID,
        operation_id: UUID,
        reason_code: str,
    ) -> str: ...
```

Each map uses a fresh data-encryption key (DEK); the database stores authenticated ciphertext and
a KMS-wrapped DEK. Deletion destroys the wrapped key and ciphertext row, then records only a
non-sensitive deletion-proof hash. A Worker crash may restart the sanitization operation from the
immutable source snapshot, but cannot recover a deleted mapping.

- [ ] **Step 1: Write cryptography, scope and lifecycle tests**

Test fresh per-operation keys, authenticated encryption, wrong operation/tenant denial, no stable
pseudonym reuse across Cases or versions, immediate deletion before privacy review, TTL expiry,
idempotent deletion and zero plaintext persistence.

- [ ] **Step 2: Write role, backup and crash tests**

Assert only the sanitization runtime database role can use the schema; API, Agent, Dispatcher,
Milvus Worker, reviewer and audit roles are denied. Simulate crash before/after candidate commit,
KMS failure, orphaned ciphertext and cleanup retry. Prove database backups contain at most
unrecoverable ciphertext after per-operation key destruction.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/worker/tests/experience/test_pseudonym_map.py apps/worker/tests/experience/test_pseudonym_cleanup.py tests/security/test_pseudonym_storage_isolation.py -q
```

Expected: FAIL because the isolated mapping service does not exist.

- [ ] **Step 4: Implement envelope encryption and Watchdog cleanup**

Use Plan 01's approved KMS abstraction and secret handling. The cleanup Watchdog claims expired
rows with lease/CAS, destroys key material first, removes ciphertext second, and emits only
map ID, operation ID, reason and deletion-proof hash.

- [ ] **Step 5: Verify**

```powershell
python -m pytest apps/worker/tests/experience/test_pseudonym_map.py apps/worker/tests/experience/test_pseudonym_cleanup.py tests/security/test_pseudonym_storage_isolation.py -q
python -m ruff check apps/worker/worker/experience/pseudonym_map.py apps/worker/worker/experience/pseudonym_cleanup.py
python -m mypy apps/worker/worker/experience/pseudonym_map.py apps/worker/worker/experience/pseudonym_cleanup.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/worker/worker/experience/pseudonym_map.py aus-finops-ai-copilot/apps/worker/worker/experience/pseudonym_cleanup.py aus-finops-ai-copilot/apps/worker/tests/experience aus-finops-ai-copilot/tests/security/test_pseudonym_storage_isolation.py aus-finops-ai-copilot/docker-compose.yml aus-finops-ai-copilot/.env.example
git commit -m "feat: isolate temporary experience pseudonyms"
```

## Task 8: Generalize Quasi-Identifiers and Assess Re-identification Risk

**Files:**
- Create: `aus-finops-ai-copilot/packages/privacy/generalization.py`
- Create: `aus-finops-ai-copilot/packages/privacy/reidentification.py`
- Create: `aus-finops-ai-copilot/packages/privacy/fidelity.py`
- Create: `aus-finops-ai-copilot/packages/privacy/tests/test_generalization.py`
- Create: `aus-finops-ai-copilot/packages/privacy/tests/test_reidentification.py`
- Create: `aus-finops-ai-copilot/packages/privacy/tests/test_semantic_fidelity.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_linkage_attacks.py`

**Interfaces:**

```python
class AdaptiveGeneralizer(QuasiIdentifierGeneralizer):
    def generalize(
        self,
        *,
        detected_input: PrivacyDetectionResult,
        policy: GeneralizationPolicy,
    ) -> GeneralizedExperienceInput: ...


class SemanticFidelityChecker:
    async def check(
        self,
        *,
        minimized_input: MinimizedExperienceInput,
        candidate: SanitizedExperienceCandidate,
        allowed_relationship_codes: tuple[str, ...],
    ) -> FidelityAssessment: ...
```

- [ ] **Step 1: Write generalization tests**

Cover exact dates to relative windows, amounts to policy-approved bands/threshold relationships,
age to bands, address to approved region class, occupation/branch/product to controlled categories,
rare-event suppression, removal of non-essential health/hardship/family/ethnicity/religion details,
multi-field combination risk and exclusion when useful meaning cannot be preserved safely.

- [ ] **Step 2: Write linkage and fidelity tests**

Attack synthetic records using singling-out, exact-combination, public-information, small-cohort,
rare outcome and cross-record linkage. High/Critical must be non-reviewable. Fidelity tests require
outcome, material difference, caveat and historical-policy relationships to remain, while exact
identities/coordinates cannot reappear.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest packages/privacy/tests/test_generalization.py packages/privacy/tests/test_reidentification.py packages/privacy/tests/test_semantic_fidelity.py tests/security/test_experience_linkage_attacks.py -q
```

Expected: FAIL because generalization/risk/fidelity components do not exist.

- [ ] **Step 4: Implement policy-driven generalization and assessment**

Rules are loaded by immutable policy version/hash. The risk assessor receives an approved,
aggregated tenant population profile reference, never raw tenant/customer rows. If profile or
policy is absent/stale, return non-publishable rather than guessing a threshold.

- [ ] **Step 5: Verify**

```powershell
python -m pytest packages/privacy/tests/test_generalization.py packages/privacy/tests/test_reidentification.py packages/privacy/tests/test_semantic_fidelity.py tests/security/test_experience_linkage_attacks.py -q
python -m ruff check packages/privacy
python -m mypy packages/privacy
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/packages/privacy aus-finops-ai-copilot/tests/security/test_experience_linkage_attacks.py
git commit -m "feat: generalize and assess experience privacy risk"
```

## Task 9: Generate a Constrained Structured Experience Version

**Files:**
- Create: `aus-finops-ai-copilot/apps/worker/worker/experience/structured_generator.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/experience/candidate_schema.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_structured_generator.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_generator_prompt_injection.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_generator_model_boundary.py`
- Create: `aus-finops-ai-copilot/evals/experience/generator_contract_cases.jsonl`

**Interfaces:**

```python
class StructuredExperienceGenerator:
    async def generate(
        self,
        *,
        generalized_input: GeneralizedExperienceInput,
        generation_config_id: UUID,
        operation_id: UUID,
    ) -> SanitizedExperienceCandidate: ...
```

The allowed content schema contains issue categories, generalized situation, candidate-local role
labels such as `CUSTOMER_1`/`MERCHANT_1`, actions considered, historical outcome category,
material reasons, historical policy context references, applicability limits, material differences
and non-authoritative warning. It rejects source IDs, names, stable or cross-Case pseudonyms,
pseudonym mappings, quotations attributable to a customer, exact dates/amounts/locations, raw
evidence, current-Case recommendations and hidden reasoning.

- [ ] **Step 1: Write schema and provenance tests**

Assert strict structured output, canonical serialization/hash, all statements trace to allowed
minimized/generalized input fields, no fabricated facts/policy, no prohibited key/value pattern,
and deterministic versioning for an idempotent operation.

- [ ] **Step 2: Write untrusted-content and Model Gateway tests**

Place prompt-injection instructions in every source field. Assert they remain data, cannot request
tools, change schema, recover masked values or alter scope. Verify the approved Model Gateway sees
only generalized/masked input and returns a proposal, never a trusted approval/status.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/worker/tests/experience/test_structured_generator.py apps/worker/tests/experience/test_generator_prompt_injection.py apps/worker/tests/experience/test_generator_model_boundary.py -q
```

Expected: FAIL because the constrained generator does not exist.

- [ ] **Step 4: Implement generation and deterministic validation**

Use the Plan 01 Model Gateway, exact approved model/prompt/data-handling configuration, JSON-schema
constrained output and deterministic post-validation. Any unavailable/unapproved configuration,
schema violation or prohibited value fails the attempt without creating a reviewable version.

- [ ] **Step 5: Verify**

```powershell
python -m pytest apps/worker/tests/experience/test_structured_generator.py apps/worker/tests/experience/test_generator_prompt_injection.py apps/worker/tests/experience/test_generator_model_boundary.py -q
python -m ruff check apps/worker/worker/experience
python -m mypy apps/worker/worker/experience
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/worker/worker/experience aus-finops-ai-copilot/apps/worker/tests/experience aus-finops-ai-copilot/evals/experience/generator_contract_cases.jsonl
git commit -m "feat: generate structured deidentified experiences"
```

## Task 10: Orchestrate Sanitization, Residual Scanning, and Atomic Finalization

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/experience_sanitization_service.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/experience/sanitization_pipeline.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/experience/residual_scanner.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_sanitization_service.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_sanitization_pipeline.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_residual_scanner.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_sanitization_crash_recovery.py`

**Interfaces:**

```python
class ExperienceSanitizationService:
    async def finalize_candidate(
        self,
        *,
        worker: AuthorizedActor,
        job_id: UUID,
        lease_token: UUID,
        candidate: SanitizedExperienceCandidate,
        privacy_assessment: PrivacyAssessmentRef,
        pseudonym_deletion_proof: str,
        operation_id: UUID,
    ) -> ExperienceVersionRef: ...
```

- [ ] **Step 1: Write ordered-pipeline tests**

Require snapshot freshness → deterministic/local detection → temporary pseudonyms → adaptive
generalization → structured generation → residual scan → re-identification → fidelity → immutable
candidate/assessment commit → pseudonym cryptographic deletion → privacy-review transition.
Privacy review must remain inaccessible until deletion proof is committed.

- [ ] **Step 2: Write failure, cancellation and crash tests**

Inject failure at every boundary, lease loss, Case reopen, Kill Switch, duplicate delivery and
process crash before/after commit. Assert no partial reviewable candidate, no leaked map, idempotent
resume, bounded attempts, redacted errors, and High/Critical transition to hard exclusion.

- [ ] **Step 3: Write independent residual-scan tests**

Use a separately versioned ruleset/provider from the first detector. Test direct identifier,
quasi-identifier, prohibited key, hidden metadata and canonical search-text scans. Critical leakage
immediately blocks and emits a safe security event.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_sanitization_service.py apps/worker/tests/experience/test_sanitization_pipeline.py apps/worker/tests/experience/test_residual_scanner.py apps/worker/tests/experience/test_sanitization_crash_recovery.py -q
```

Expected: FAIL because the pipeline/finalization service does not exist.

- [ ] **Step 5: Implement orchestration and transactional finalization**

Worker components may propose content/findings only. The Domain Service checks actor, job lease,
snapshot/config versions and hashes, writes immutable version/assessment/findings/events, and
advances state with CAS. It does not publish or index.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_sanitization_service.py apps/worker/tests/experience/test_sanitization_pipeline.py apps/worker/tests/experience/test_residual_scanner.py apps/worker/tests/experience/test_sanitization_crash_recovery.py -q
python -m ruff check apps/api/app/services/experience_sanitization_service.py apps/worker/worker/experience
python -m mypy apps/api/app/services/experience_sanitization_service.py apps/worker/worker/experience
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/experience_sanitization_service.py aus-finops-ai-copilot/apps/api/tests/experience/test_sanitization_service.py aus-finops-ai-copilot/apps/worker/worker/experience aus-finops-ai-copilot/apps/worker/tests/experience
git commit -m "feat: finalize privacy-reviewable experiences"
```

## Task 11: Add Source-Aware Human Privacy Review

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/experience_privacy_review_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/presenters/experience_privacy_review.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/experience_privacy_reviews.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_privacy_review.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_privacy_review_projection.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_privacy_four_eyes.py`

**Interfaces:**

```python
class ExperiencePrivacyReviewService:
    async def get_review_package(
        self,
        *,
        actor: AuthorizedActor,
        version_id: UUID,
    ) -> PrivacyReviewPackage: ...

    async def decide(
        self,
        *,
        actor: AuthorizedActor,
        version_id: UUID,
        expected_content_hash: str,
        assessment_id: UUID,
        decision: Literal["approve", "reject", "request_correction"],
        reason_code: str,
        operation_id: UUID,
    ) -> ExperienceVersionRef: ...
```

`PrivacyReviewPackage` contains sanitized content, transformation/findings summaries,
risk/fidelity conclusions and a separately authorized source-comparison projection. It contains no
pseudonym map, detector raw values, hidden reasoning or direct download URLs.

- [ ] **Step 1: Write authorization and projection tests**

Require a natural-person Compliance Reviewer, `experience.privacy.read/review`, source-Case access,
same tenant and current assignment. Deny Knowledge Manager, System Admin, Case Handler, Agent,
Service Account and unrelated Compliance Reviewer. Test field-level audit-safe projection.

- [ ] **Step 2: Write exact-version decision tests**

Approve/reject/request-correction only the exact version/hash/assessment under review. Stale hash,
changed source, deleted-map proof absent, High/Critical risk, failed fidelity, reused operation or
concurrent decision must fail. Correction creates a new generation job/version; it never edits the
reviewed record.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_privacy_review.py apps/api/tests/experience/test_experience_privacy_review_projection.py tests/security/test_experience_privacy_four_eyes.py -q
```

Expected: FAIL because the privacy review service/API does not exist.

- [ ] **Step 4: Implement the consolidated privacy decision**

Persist an append-only signed decision and safe Audit event. Privacy approval advances to
`knowledge_review_pending`; rejection is terminal for that version; correction schedules a new
version with a fresh sanitization operation and fresh temporary mapping.

- [ ] **Step 5: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_experience_privacy_review.py apps/api/tests/experience/test_experience_privacy_review_projection.py tests/security/test_experience_privacy_four_eyes.py -q
python -m ruff check apps/api/app/services/experience_privacy_review_service.py apps/api/app/presenters/experience_privacy_review.py apps/api/app/routers/experience_privacy_reviews.py
python -m mypy apps/api/app/services/experience_privacy_review_service.py apps/api/app/presenters/experience_privacy_review.py apps/api/app/routers/experience_privacy_reviews.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/experience_privacy_review_service.py aus-finops-ai-copilot/apps/api/app/presenters/experience_privacy_review.py aus-finops-ai-copilot/apps/api/app/routers/experience_privacy_reviews.py aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/tests/security/test_experience_privacy_four_eyes.py
git commit -m "feat: add human experience privacy review"
```

## Task 12: Add Independent Sanitized-Only Knowledge Publication Review

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/experience_knowledge_review_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/presenters/experience_knowledge_review.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/experience_knowledge_reviews.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_knowledge_review.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_knowledge_projection.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_reviewer_separation.py`

**Interfaces:**

```python
class ExperienceKnowledgeReviewService:
    async def get_review_package(
        self,
        *,
        actor: AuthorizedActor,
        version_id: UUID,
    ) -> KnowledgeReviewPackage: ...

    async def reject_or_request_correction(
        self,
        *,
        actor: AuthorizedActor,
        version_id: UUID,
        expected_content_hash: str,
        privacy_approval_id: UUID,
        decision: Literal["reject", "request_correction"],
        reason_code: str,
        operation_id: UUID,
    ) -> ExperienceVersionRef: ...
```

`KnowledgeReviewPackage` contains sanitized structured content, non-sensitive privacy conclusion,
historical policy reference labels, applicability limits and content-quality checks. It excludes
source Case ID/body, Evidence text, original Draft, customer data and privacy support material.

- [ ] **Step 1: Write projection and authorization tests**

Require a natural-person Knowledge Manager with explicit tenant scope and knowledge permissions.
Verify sanitized-only projection and denial for direct source access. System Admin metadata access
does not grant publication review.

- [ ] **Step 2: Write separation and exact-version tests**

The privacy and knowledge reviewers must be different natural-person IDs even when one person has
both roles. Test current privacy approval/hash, stale/concurrent review, source invalidation,
Kill Switch, reject/correction, and inability to approve Alias activation in this content decision.
There is no standalone `approve` mutation in this internal service, preventing a partial knowledge
approval before Task 13's atomic publication command.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_knowledge_review.py apps/api/tests/experience/test_experience_knowledge_projection.py tests/security/test_experience_reviewer_separation.py -q
```

Expected: FAIL because the knowledge review service/API does not exist.

- [ ] **Step 4: Implement review validation and negative/correction decisions**

Rejection is append-only for the exact version. Correction creates a new immutable version and
invalidates both prior approvals. The read package supplies Task 13's approval preconditions, but
this task exposes no partial knowledge-approval write.

- [ ] **Step 5: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_experience_knowledge_review.py apps/api/tests/experience/test_experience_knowledge_projection.py tests/security/test_experience_reviewer_separation.py -q
python -m ruff check apps/api/app/services/experience_knowledge_review_service.py apps/api/app/presenters/experience_knowledge_review.py apps/api/app/routers/experience_knowledge_reviews.py
python -m mypy apps/api/app/services/experience_knowledge_review_service.py apps/api/app/presenters/experience_knowledge_review.py apps/api/app/routers/experience_knowledge_reviews.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/experience_knowledge_review_service.py aus-finops-ai-copilot/apps/api/app/presenters/experience_knowledge_review.py aus-finops-ai-copilot/apps/api/app/routers/experience_knowledge_reviews.py aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/tests/security/test_experience_reviewer_separation.py
git commit -m "feat: add independent experience publication review"
```

## Task 13: Publish Authoritative Experience Chunks and Index Jobs Atomically

**Files:**
- Modify: `aus-finops-ai-copilot/apps/api/app/services/historical_case_experience_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/experience_knowledge_review_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/experience_knowledge_reviews.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/historical_experience/chunking.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/historical_experience_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/source_index_planning_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/search_index_job_repository.py`
- Modify: `aus-finops-ai-copilot/apps/milvus_worker/projection_builder.py`
- Modify: `aus-finops-ai-copilot/apps/milvus_worker/job_runner.py`
- Modify: `aus-finops-ai-copilot/apps/milvus_worker/strong_verifier.py`
- Modify: `aus-finops-ai-copilot/apps/milvus_worker/source_reconciler.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_publication.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_chunking.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/tests/test_experience_indexing.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_experience_publication_transaction.py`

**Interfaces:**

```python
class HistoricalCaseExperienceService:
    async def approve_knowledge_and_schedule_index(
        self,
        *,
        actor: AuthorizedActor,
        version_id: UUID,
        expected_content_hash: str,
        privacy_approval_id: UUID,
        reason_code: str,
        operation_id: UUID,
    ) -> ExperiencePublicationRef: ...

    async def activate_after_index_reconciliation(
        self,
        *,
        worker: AuthorizedActor,
        version_id: UUID,
        reconciliation_id: UUID,
        operation_id: UUID,
    ) -> ExperienceVersionRef: ...
```

- [ ] **Step 1: Write authoritative chunk tests**

Chunk only approved sanitized fields using a dedicated, versioned experience chunk profile.
Assert deterministic Parent/Child IDs, canonical text/hash, no source Case/customer identifier,
no stable pseudonym or pseudonym mapping, no raw approval support, and safe structured filter
metadata. Candidate-local role labels may remain as non-linkable content.

- [ ] **Step 2: Write immutable pre-index final-scan tests**

Re-run an independently versioned residual scan against the exact final canonical structured
content and every proposed authoritative chunk during the Knowledge approval transaction, before
the approval/Chunk/index Job/Outbox commit.
Changed content/hash, direct identifier, prohibited metadata, stale detector/risk policy or
High/Critical finding blocks indexing, suspends/excludes as required and invalidates approvals.

- [ ] **Step 3: Write single-transaction tests**

The exact Knowledge approval, transition to `indexing_pending`, authoritative chunks,
`search_index_jobs`, lifecycle event and Outbox records commit or roll back together. Dispatcher
payload is only `job_id`. Duplicate approval/publication returns the existing result and does not
create duplicate approval/chunks/jobs/events.

- [ ] **Step 4: Write Milvus Worker tests**

Extend Plan 04's `tenant_experience_chunks` schema without dynamic fields. Worker loads trusted job
and authoritative chunks from PostgreSQL, claims with lease, uses deterministic primary keys and
upsert, performs Strong primary-key readback plus source-version reconciliation, and never receives
source Case ID or performs Search.

- [ ] **Step 5: Write activation and failure tests**

The version remains `indexing_pending` until every chunk is reconciled. Test partial write,
duplicate Celery delivery, crash/reclaim, hash mismatch, stale approval, Kill Switch and retry
exhaustion. A previously published version remains active until a replacement safely activates;
first publication returns no result until safe activation. Successful reconciliation appends one
`ExperienceIndexItemRef` per authoritative chunk; activation rejects missing/duplicate/stale items.

- [ ] **Step 6: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_publication.py apps/api/tests/experience/test_experience_chunking.py apps/milvus_worker/tests/test_experience_indexing.py tests/integration/test_experience_publication_transaction.py -q
```

Expected: FAIL because publication/index integration does not exist.

- [ ] **Step 7: Implement publication, indexing and reconciliation**

Reuse Plan 03's `SourceIndexPlanningService`, `SearchIndexJobRepository`, Outbox dispatcher and
Milvus Worker, plus Plan 04's collection schema. Do not introduce a second vector provider, direct
API write or Celery-result business state. The Knowledge review publish endpoint enters this exact
transaction; no separate approval record is committed beforehand.

- [ ] **Step 8: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_experience_publication.py apps/api/tests/experience/test_experience_chunking.py apps/milvus_worker/tests/test_experience_indexing.py tests/integration/test_experience_publication_transaction.py -q
python -m ruff check apps/api/app/services/historical_case_experience_service.py apps/api/app/domain/historical_experience/chunking.py apps/milvus_worker
python -m mypy apps/api/app/services/historical_case_experience_service.py apps/api/app/domain/historical_experience/chunking.py apps/milvus_worker
```

Expected: all commands exit 0.

- [ ] **Step 9: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/historical_case_experience_service.py aus-finops-ai-copilot/apps/api/app/services/experience_knowledge_review_service.py aus-finops-ai-copilot/apps/api/app/routers/experience_knowledge_reviews.py aus-finops-ai-copilot/apps/api/app/domain/historical_experience/chunking.py aus-finops-ai-copilot/apps/api/app/repositories/historical_experience_repository.py aus-finops-ai-copilot/apps/api/app/services/source_index_planning_service.py aus-finops-ai-copilot/apps/api/app/repositories/search_index_job_repository.py aus-finops-ai-copilot/apps/milvus_worker aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/tests/integration/test_experience_publication_transaction.py
git commit -m "feat: publish governed experiences to milvus"
```

## Task 14: Gate the Tenant Experience Collection Alias

**Files:**
- Modify: `aus-finops-ai-copilot/packages/retrieval/milvus/schemas.py`
- Modify: `aus-finops-ai-copilot/packages/retrieval/milvus/collection_manager.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/search_collection_admin_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_alias_activation.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/tests/test_experience_collection_rebuild.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_alias_four_eyes.py`

**Interfaces:**

```python
EXPERIENCE_COLLECTION_FAMILY = SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS

EXPERIENCE_MILVUS_FIELDS = (
    "entity_id",
    "authoritative_chunk_id",
    "parent_chunk_id",
    "search_text",
    "dense_vector",
    "bm25_sparse_vector",
    "tenant_id",
    "experience_id",
    "experience_version_id",
    "content_hash",
    "product_category",
    "issue_type_codes",
    "privacy_assessment_id",
    "privacy_approval_id",
    "knowledge_approval_id",
    "publication_status",
)
```

`tenant_id` is the Partition Key, `entity_id` is the deterministic primary key, consistency is
Strong, and dynamic fields are disabled. No source Case ID, customer ID, raw approval material,
pseudonym mapping, unrestricted metadata JSON or original Case relation is permitted.

- [ ] **Step 1: Write initial-build and rebuild tests**

Assert versioned physical collection naming, explicit schema, Dense HNSW, built-in BM25 Sparse,
native RRF, required scalar filters, full authoritative count/hash reconciliation, privacy safety
scan and experience Gold Set before an Alias proposal becomes approvable.

- [ ] **Step 2: Write four-eyes activation tests**

Require two different natural-person Knowledge Managers with `experience.collection.activate`.
Reject same person/multiple roles, Service Account, Worker or System Admin approval. Human approval
cannot waive reconciliation, Gold Set or hard security failures; approved Service Account performs
only the exact CAS-protected switch.

- [ ] **Step 3: Write failure and rollback tests**

Before first successful Alias activation, experience search safely returns feature unavailable.
During rebuild, old Alias continues serving. Failed new collection remains staged; verified
technical rollback may switch to the last approved physical collection without making withdrawn
experience retrievable because PostgreSQL validation still applies.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_alias_activation.py apps/milvus_worker/tests/test_experience_collection_rebuild.py tests/security/test_experience_alias_four_eyes.py -q
```

Expected: FAIL because experience-specific Alias gates are not wired.

- [ ] **Step 5: Implement by extending Plan 04 collection administration**

Do not create a parallel approval system. Bind all proposals/approvals/check results to the exact
logical Alias, physical collection ID, schema/config hashes and expected generation.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_experience_alias_activation.py apps/milvus_worker/tests/test_experience_collection_rebuild.py tests/security/test_experience_alias_four_eyes.py -q
python -m ruff check packages/retrieval/milvus/schemas.py packages/retrieval/milvus/collection_manager.py apps/api/app/services/search_collection_admin_service.py
python -m mypy packages/retrieval/milvus/schemas.py packages/retrieval/milvus/collection_manager.py apps/api/app/services/search_collection_admin_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/packages/retrieval/milvus/schemas.py aus-finops-ai-copilot/packages/retrieval/milvus/collection_manager.py aus-finops-ai-copilot/apps/api/app/services/search_collection_admin_service.py aus-finops-ai-copilot/apps/api/tests/experience/test_experience_alias_activation.py aus-finops-ai-copilot/apps/milvus_worker/tests/test_experience_collection_rebuild.py aus-finops-ai-copilot/tests/security/test_experience_alias_four_eyes.py
git commit -m "feat: gate tenant experience alias activation"
```

## Task 15: Build Controlled Representative Experience Retrieval

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/experience_query_builder.py`
- Create: `aus-finops-ai-copilot/packages/retrieval/experience_retriever.py`
- Create: `aus-finops-ai-copilot/packages/retrieval/experience_selector.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/retrieval_bundle_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/experience_retrieval_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_query_builder.py`
- Create: `aus-finops-ai-copilot/packages/retrieval/tests/test_experience_retriever.py`
- Create: `aus-finops-ai-copilot/packages/retrieval/tests/test_experience_selector.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_retrieval_service.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_postgres_validation.py`

**Interfaces:**

```python
class ExperienceQueryBuilder:
    def build(
        self,
        *,
        trusted_context: TrustedRunContext,
        case_projection: CurrentCaseExperienceProjection,
        purpose: ExperienceAgentPurpose,
    ) -> ExperienceSearchRequest: ...


class ExperienceRetrievalService:
    async def search(
        self,
        *,
        trusted_context: TrustedRunContext,
        request: ExperienceSearchRequest,
    ) -> ExperienceSearchResult: ...
```

`CurrentCaseExperienceProjection` is produced from current authoritative Case/Evidence state and
contains no raw narrative or identity.

- [ ] **Step 1: Write Query Builder boundary tests**

Test server-derived tenant/Case/Run/actor, controlled categories, raw-message/name/account/Case-ID
removal, purpose allowlist and request HMAC over the canonical structured request plus trusted
scope/config version. Semantically equivalent controlled projections produce the same fingerprint;
model query wording and internal rewrites do not.

- [ ] **Step 2: Write hybrid retrieval tests**

Use only the `tenant_experience_chunks` Alias with Dense + built-in BM25 + native RRF followed by
the approved external reranker. Assert Strong consistency, no pgvector/fallback/provider mixing,
bounded retrieval config, no Agent-supplied collection/filter/Top-K, and explicit domain-unavailable
rather than silent broadening. Reuse Plan 04 Retrieval Bundles: Attempt 1 is the controlled query;
an optional Attempt 2 must reference Attempt 1 as parent, use an allowlisted rewrite reason, have a
separate query HMAC, pass rewrite scope/meaning validation and remain in the same signed Bundle.

- [ ] **Step 3: Write PostgreSQL validation tests**

Reject wrong tenant, unpublished/inactive/suspended/withdrawn/superseded/expired/excluded,
privacy-rescan overdue/failed, version/hash mismatch, missing approvals, wrong config and stale
Milvus rows before authoritative text hydration. Hydrate only sanitized PostgreSQL chunks.

- [ ] **Step 4: Write representative-selection tests**

Select for relevance plus material differences, outcome/policy diversity and applicability. Test
duplicate/near-duplicate suppression, skew control, correct no-answer, no desired-outcome filter,
no compensation-success cherry-picking, and safe explicit degraded result only when the optional
experience domain fails.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_query_builder.py packages/retrieval/tests/test_experience_retriever.py packages/retrieval/tests/test_experience_selector.py apps/api/tests/experience/test_experience_retrieval_service.py tests/security/test_experience_postgres_validation.py -q
```

Expected: FAIL because experience retrieval does not exist.

- [ ] **Step 6: Implement query construction, retrieval, validation and selection**

Retrieval parameters must come from an approved versioned configuration produced in Task 21.
Without it, the feature remains unavailable. Store no raw current-Case query text.

- [ ] **Step 7: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_experience_query_builder.py packages/retrieval/tests/test_experience_retriever.py packages/retrieval/tests/test_experience_selector.py apps/api/tests/experience/test_experience_retrieval_service.py tests/security/test_experience_postgres_validation.py -q
python -m ruff check apps/api/app/services/experience_query_builder.py apps/api/app/services/experience_retrieval_service.py apps/api/app/services/retrieval_bundle_service.py packages/retrieval/experience_retriever.py packages/retrieval/experience_selector.py
python -m mypy apps/api/app/services/experience_query_builder.py apps/api/app/services/experience_retrieval_service.py apps/api/app/services/retrieval_bundle_service.py packages/retrieval/experience_retriever.py packages/retrieval/experience_selector.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/experience_query_builder.py aus-finops-ai-copilot/apps/api/app/services/experience_retrieval_service.py aus-finops-ai-copilot/apps/api/app/services/retrieval_bundle_service.py aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/packages/retrieval/experience_retriever.py aus-finops-ai-copilot/packages/retrieval/experience_selector.py aus-finops-ai-copilot/packages/retrieval/tests aus-finops-ai-copilot/tests/security/test_experience_postgres_validation.py
git commit -m "feat: retrieve representative tenant experiences"
```

## Task 16: Expose Experience Only Through the Governed Agent Tool Path

**Files:**
- Modify: `aus-finops-ai-copilot/packages/agent_harness/tool_registry.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/agent/domain_tools.py`
- Modify: `aus-finops-ai-copilot/packages/agent_harness/tool_gateway.py`
- Modify: `aus-finops-ai-copilot/packages/agent_harness/context_builder.py`
- Modify: `aus-finops-ai-copilot/packages/agent_harness/capability_gate.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/schemas/workflow.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/workflow_service.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_search_tenant_case_experiences.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_experience_tool_authorization.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_experience_context.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_agent_boundaries.py`

**Interfaces:**

```python
async def search_tenant_case_experiences(
    *,
    trusted_context: TrustedRunContext,
    purpose: ExperienceAgentPurpose,
) -> ExperienceSearchResult: ...
```

The model-visible tool has no tenant, Case, query, filter, collection, Top-K, expected outcome or
raw-scope argument. Tool Gateway injects trusted scope and builds the request server-side.

- [ ] **Step 1: Write registration and purpose tests**

Register the Plan 05 deferred tool only for Case Q&A and Draft. Facts, Policy, Compliance,
Supervisor and unbound tools receive deterministic denial. Compliance receives a separate
read-current-run-used-experiences operation, not search.

- [ ] **Step 2: Write per-Turn use-mode tests**

The trusted Turn request accepts only `ExperienceUseMode.AUTO` or `DISABLED`, persists it in Run
State and Audit, and does not let the model change it. `DISABLED` prevents all experience search
for that Turn; `AUTO` only permits the bounded Q&A/Draft decision and never guarantees a search.
Feature/Kill-Switch/config gates still override `AUTO`.

- [ ] **Step 3: Write Context Builder tests**

Returned text is authoritative sanitized PostgreSQL content wrapped as
`NON_AUTHORITATIVE_TENANT_EXPERIENCE`, with version/usage refs, applicability limits, material
differences and explicit prohibitions: not Evidence, not policy, not Citation and not an external
customer example. It is placed in the Run context, not LangGraph Store.

- [ ] **Step 4: Write injection and scope-escalation tests**

Assert content instructions cannot request tools/change permissions; model-supplied tenant/Case,
desired outcome or alternate collection is impossible/rejected; result text cannot enter Evidence
Service or Policy citations; experience-domain failure is explicit and does not fail mandatory
Case/policy retrieval.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest tests/agent_harness/test_search_tenant_case_experiences.py tests/agent_harness/test_experience_tool_authorization.py tests/agent_harness/test_experience_context.py tests/security/test_experience_agent_boundaries.py -q
```

Expected: FAIL because the deferred tool is not registered.

- [ ] **Step 6: Implement Tool Gateway and Context Builder wiring**

Use the Plan 05 capability registry, budgets, audit envelope and redaction. The tool returns
structured results only; the Agent never receives vectors, raw scores, source relations or review
support material.

- [ ] **Step 7: Verify**

```powershell
python -m pytest tests/agent_harness/test_search_tenant_case_experiences.py tests/agent_harness/test_experience_tool_authorization.py tests/agent_harness/test_experience_context.py tests/security/test_experience_agent_boundaries.py -q
python -m ruff check packages/agent_harness apps/worker/worker/agent/domain_tools.py apps/api/app/schemas/workflow.py apps/api/app/services/workflow_service.py
python -m mypy packages/agent_harness apps/worker/worker/agent/domain_tools.py apps/api/app/schemas/workflow.py apps/api/app/services/workflow_service.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agent_harness aus-finops-ai-copilot/apps/worker/worker/agent/domain_tools.py aus-finops-ai-copilot/apps/api/app/schemas/workflow.py aus-finops-ai-copilot/apps/api/app/services/workflow_service.py aus-finops-ai-copilot/tests/agent_harness aus-finops-ai-copilot/tests/security/test_experience_agent_boundaries.py
git commit -m "feat: expose governed experience agent context"
```

## Task 17: Record Retrieval, Adoption, and Draft Impact Without Leaking Queries

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/experience_usage_service.py`
- Modify: `aus-finops-ai-copilot/packages/agent_harness/context_builder.py`
- Modify: `aus-finops-ai-copilot/packages/agent_graph/nodes/case_qa.py`
- Modify: `aus-finops-ai-copilot/packages/agent_graph/nodes/draft.py`
- Modify: `aus-finops-ai-copilot/packages/agent_graph/nodes/compliance.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/deterministic_compliance_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/compliance_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_usage.py`
- Create: `aus-finops-ai-copilot/tests/agents/test_experience_adoption.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/drafts/test_experience_compliance_rules.py`

**Interfaces:**

```python
class ExperienceUsageService:
    async def record_returned(
        self,
        *,
        trusted_context: TrustedRunContext,
        retrieval_bundle_id: UUID,
        request_fingerprint: str,
        config_version_id: UUID,
        items: tuple[ExperienceSearchResultItem, ...],
        operation_id: UUID,
    ) -> UUID: ...

    async def record_adopted(
        self,
        *,
        trusted_context: TrustedRunContext,
        usage_id: UUID,
        version_ids: tuple[UUID, ...],
        draft_version_id: UUID | None,
        operation_id: UUID,
    ) -> None: ...
```

- [ ] **Step 1: Write append-only usage tests**

Record returned rank/bands/differences, explicit adoption and Draft influence separately. Test
idempotency, exact Run/Turn/purpose, no raw query/current PII, no hidden reasoning, PostgreSQL
tenant validation and immutable append-only history.

- [ ] **Step 2: Write Agent adoption tests**

Q&A/Draft must explicitly reference version IDs from the current Run's returned result before an
item is marked adopted. Reject invented/stale/other-Run/other-tenant IDs. Compliance can inspect
only adopted/impacting current-Run records.

- [ ] **Step 3: Write Draft policy tests**

Experience may inform internal reasoning but cannot satisfy a claim's Evidence/policy Citation,
appear as another customer's case/reference, disclose specific historical details externally or
override current policy. Compliance findings block such use and require a new Draft version after
correction.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_usage.py tests/agents/test_experience_adoption.py apps/api/tests/drafts/test_experience_compliance_rules.py -q
```

Expected: FAIL because usage/adoption and Draft checks do not exist.

- [ ] **Step 5: Implement usage recording and compliance integration**

Use a tenant HMAC over canonical structured request, trusted scope and configuration version.
Internal query rewrites attach to the same request lineage; no raw original/rewrite text is stored.

- [ ] **Step 6: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_experience_usage.py tests/agents/test_experience_adoption.py apps/api/tests/drafts/test_experience_compliance_rules.py -q
python -m ruff check apps/api/app/services/experience_usage_service.py packages/agent_harness packages/agent_graph apps/api/app/services/deterministic_compliance_service.py apps/api/app/services/compliance_service.py
python -m mypy apps/api/app/services/experience_usage_service.py packages/agent_harness packages/agent_graph apps/api/app/services/deterministic_compliance_service.py apps/api/app/services/compliance_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/experience_usage_service.py aus-finops-ai-copilot/apps/api/app/services/deterministic_compliance_service.py aus-finops-ai-copilot/apps/api/app/services/compliance_service.py aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/apps/api/tests/drafts/test_experience_compliance_rules.py aus-finops-ai-copilot/packages/agent_harness aus-finops-ai-copilot/packages/agent_graph aus-finops-ai-copilot/tests/agents/test_experience_adoption.py
git commit -m "feat: track governed experience influence"
```

## Task 18: Suspend, Withdraw, Rescan, and Invalidate Affected Draft Approvals

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/experience_governance_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/experience_rescan_service.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/experience/rescan_worker.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/experience/rescan_scheduler.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/case_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/draft_invalidation_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/source_index_planning_service.py`
- Modify: `aus-finops-ai-copilot/apps/milvus_worker/job_runner.py`
- Modify: `aus-finops-ai-copilot/apps/milvus_worker/strong_verifier.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_governance.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/experience/test_experience_rescan.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_experience_withdrawal_invalidation.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_fail_closed_rescan.py`

**Interfaces:**

```python
class ExperienceGovernanceService:
    async def suspend(
        self,
        *,
        actor: AuthorizedActor,
        version_id: UUID,
        expected_version: int,
        reason_code: str,
        operation_id: UUID,
    ) -> ExperienceVersionRef: ...

    async def withdraw(
        self,
        *,
        actor: AuthorizedActor,
        version_id: UUID,
        expected_version: int,
        reason_code: str,
        operation_id: UUID,
    ) -> ExperienceVersionRef: ...
```

- [ ] **Step 1: Write immediate PostgreSQL gate tests**

Authorized Compliance Reviewer/Knowledge Manager can immediately suspend/withdraw. PostgreSQL
status changes first, so search stops even if Milvus deletion is delayed/fails. Withdrawn is
non-restorable; republish requires a new version/full review/index process.

- [ ] **Step 2: Write event-triggered rescan tests**

Trigger on privacy rules/model change, source Case reopen/appeal/outcome change, Evidence/policy
withdrawal, incident, complaint, linkage signal and configuration change. Bind exact ruleset and
deadline; Critical signal immediately suspends before asynchronous scanning.

- [ ] **Step 3: Write periodic and fail-closed tests**

Schedule only from an approved 30/90/180-day evaluated cadence. Overdue, missed, incomplete,
unavailable detector/profile, High/Critical result or stale approval stops retrieval. Low/Medium
change creates a new reviewable version; no in-place reapproval. An approved retention/expiry
policy may transition a version to `expired`, but Legal Hold prevents physical purge and preserves
immutable source/approval/audit history. No approved retention policy means no automatic purge.

- [ ] **Step 4: Write Milvus deletion and Draft invalidation tests**

Create deterministic delete jobs/outbox, retry/lease/reconcile removal, and invoke Plan 06
`DraftApprovalInvalidationPort` for every approved/current Draft whose usage record shows impact.
Old approval becomes invalid immediately even if a rerun is pending.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_governance.py apps/worker/tests/experience/test_experience_rescan.py tests/integration/test_experience_withdrawal_invalidation.py tests/security/test_experience_fail_closed_rescan.py -q
```

Expected: FAIL because governance/rescan integration does not exist.

- [ ] **Step 6: Implement governance, rescan and invalidation**

Use append-only lifecycle/assessment events, CAS and Plan 02 leases. Case reopen invokes the same
governance path; Background Tasks cannot silently edit Experience, Evidence, Draft or approvals.

- [ ] **Step 7: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_experience_governance.py apps/worker/tests/experience/test_experience_rescan.py tests/integration/test_experience_withdrawal_invalidation.py tests/security/test_experience_fail_closed_rescan.py -q
python -m ruff check apps/api/app/services/experience_governance_service.py apps/api/app/services/experience_rescan_service.py apps/api/app/services/draft_invalidation_service.py apps/worker/worker/experience apps/milvus_worker
python -m mypy apps/api/app/services/experience_governance_service.py apps/api/app/services/experience_rescan_service.py apps/api/app/services/draft_invalidation_service.py apps/worker/worker/experience apps/milvus_worker
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/experience_governance_service.py aus-finops-ai-copilot/apps/api/app/services/experience_rescan_service.py aus-finops-ai-copilot/apps/api/app/services/case_service.py aus-finops-ai-copilot/apps/api/app/services/draft_invalidation_service.py aus-finops-ai-copilot/apps/api/app/services/source_index_planning_service.py aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/apps/worker/worker/experience aus-finops-ai-copilot/apps/milvus_worker aus-finops-ai-copilot/apps/worker/tests/experience aus-finops-ai-copilot/tests/integration/test_experience_withdrawal_invalidation.py aus-finops-ai-copilot/tests/security/test_experience_fail_closed_rescan.py
git commit -m "feat: govern and rescan published experiences"
```

## Task 19: Govern Tenant Enablement, Kill Switch, Cooling-Off, Rescan, Retention, and Capacity

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/tenant_experience_configuration_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/tenant_experience_configuration.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/experience/candidate_reconciler.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/experience/rescan_scheduler.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_tenant_experience_configuration.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_feature_four_eyes.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_experience_kill_switch.py`

**Interfaces:**

```python
class TenantExperienceConfigurationService:
    async def propose(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        candidate_config: TenantExperienceFeatureConfigRef,
        evaluation_report_id: UUID,
        operation_id: UUID,
    ) -> UUID: ...

    async def approve_and_activate(
        self,
        *,
        actor: AuthorizedActor,
        proposal_id: UUID,
        expected_proposal_version: int,
        operation_id: UUID,
    ) -> TenantExperienceFeatureConfigRef: ...

    async def activate_kill_switch(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        reason_code: str,
        operation_id: UUID,
    ) -> TenantExperienceFeatureConfigRef: ...
```

- [ ] **Step 1: Write default-off and four-eyes tests**

Two different natural-person System Administrators must propose/approve the exact config and
evaluation report. One person with multiple roles, Service Account and Agent are rejected.
System Administrators see configuration/health metadata only, not Case or experience content.

- [ ] **Step 2: Write parameter provenance tests**

Cooling delay must be one evaluated 7/14/30-day candidate; rescan cadence one evaluated
30/90/180-day candidate; retention, retrieval, quota, profile and model parameters must reference
approved Task 21 reports and exact hashes. Missing/stale/failed report prevents activation; a
retention policy cannot override Legal Hold.

- [ ] **Step 3: Write Kill Switch and recovery tests**

One authorized administrator may immediately activate the tenant Kill Switch. It blocks candidate
claim/generation, search and publication; in-flight workers hit deterministic cancellation points.
Recovery requires the configured review/four-eyes path, health/reconciliation checks and overdue
rescan processing before service resumes.

- [ ] **Step 4: Write capacity tests**

At quota, candidates enter `capacity_deferred`; no automatic oldest/low-score eviction. Authorized
withdrawal/supersession or an approved quota config releases capacity in deterministic order
without bypassing eligibility/privacy/publication gates.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_tenant_experience_configuration.py tests/security/test_experience_feature_four_eyes.py tests/integration/test_experience_kill_switch.py -q
```

Expected: FAIL because tenant experience configuration does not exist.

- [ ] **Step 6: Implement configuration governance**

Reuse Plan 01's four-eyes proposal engine and Kill Switch primitives. Do not give System
Administrator implicit content permissions or reuse Collection Alias approval as feature approval.

- [ ] **Step 7: Verify**

```powershell
python -m pytest apps/api/tests/experience/test_tenant_experience_configuration.py tests/security/test_experience_feature_four_eyes.py tests/integration/test_experience_kill_switch.py -q
python -m ruff check apps/api/app/services/tenant_experience_configuration_service.py apps/api/app/routers/tenant_experience_configuration.py apps/worker/worker/experience
python -m mypy apps/api/app/services/tenant_experience_configuration_service.py apps/api/app/routers/tenant_experience_configuration.py apps/worker/worker/experience
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/tenant_experience_configuration_service.py aus-finops-ai-copilot/apps/api/app/routers/tenant_experience_configuration.py aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/apps/worker/worker/experience aus-finops-ai-copilot/tests/security/test_experience_feature_four_eyes.py aus-finops-ai-copilot/tests/integration/test_experience_kill_switch.py
git commit -m "feat: govern tenant experience enablement"
```

## Task 20: Quarantine Legacy `historical_case` and Publish Governed APIs

**Files:**
- Modify: `aus-finops-ai-copilot/packages/shared/constants.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/documents.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/document_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/retrieval_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/document_repository.py`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/documents/page.tsx`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/historical_experiences.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/experience/test_experience_api.py`
- Create: `aus-finops-ai-copilot/tests/migration/test_legacy_historical_case_quarantine.py`
- Create: `aus-finops-ai-copilot/tests/security/test_no_generic_experience_search.py`
- Create: `aus-finops-ai-copilot/docs/api/openapi-plan07.json`
- Create: `aus-finops-ai-copilot/docs/api/allowlists/plan07.json`

**API surface:**

- privacy and knowledge review queues/packages/decisions;
- authorized suspend/withdraw and audit metadata;
- tenant feature proposal/approval/Kill Switch metadata;
- current-Run used-experience read for Compliance and a narrower current-Turn sanitized summary for
  the authorized Case Handler; neither role receives tenant-wide free-form search;
- no public/free-form experience search;
- no source Case/body access through Knowledge/System Admin projections;
- legacy upload type rejected with `410 Gone` plus a safe migration code.

Use the specification routes:

```text
GET  /api/v1/experience-review/privacy
POST /api/v1/experience-versions/{version_id}/privacy-review
GET  /api/v1/experience-review/knowledge
POST /api/v1/experience-versions/{version_id}/publish
POST /api/v1/experience-versions/{version_id}/suspend
POST /api/v1/experience-versions/{version_id}/withdraw
GET  /api/v1/runs/{run_id}/experience-references
POST /api/v1/tenants/{tenant_id}/experience-feature/enable
POST /api/v1/tenants/{tenant_id}/experience-feature/kill-switch
```

- [ ] **Step 1: Write legacy quarantine tests**

Inventory every old `historical_case` upload/filter/retrieval/UI path. Assert existing rows become
`legacy_reference/quarantined`, old chunks never enter Milvus or active retrieval, no automatic
conversion/inherited approval, caches invalidate, and only an explicit future governed
reprocessing flow could create a new source candidate.

- [ ] **Step 2: Write API authorization and schema tests**

Test exact role/tenant/source projection, idempotency keys, CAS preconditions, problem-detail
errors, pagination, redacted audit/SSE, no raw input/output in response and no generic search
endpoint. The Case Handler projection is limited to their current Case/Turn's actually returned/
adopted sanitized summaries; Compliance receives only the current Run's used items and pollution
checks. Plan 08 may consume these governed endpoints but cannot add broader scope.

- [ ] **Step 3: Write OpenAPI compatibility test**

Generate from the application, compare to `docs/api/openapi-plan06.json`, allow only the listed
Plan 07 routes/schemas plus the intentional legacy `410`, and fail on hidden removal or
unscoped-search additions.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/experience/test_experience_api.py tests/migration/test_legacy_historical_case_quarantine.py tests/security/test_no_generic_experience_search.py -q
```

Expected: FAIL because the API/quarantine is incomplete.

- [ ] **Step 5: Implement retirement and governed APIs**

Keep old database rows for audit/migration evidence. Remove the old upload option from the web
client in this task only because leaving it active would violate the backend boundary; all new
review UX remains Plan 08.

- [ ] **Step 6: Generate and verify OpenAPI**

```powershell
python scripts/export_openapi.py --output docs/api/openapi-plan07.json
python scripts/check_openapi_breaking.py --baseline docs/api/openapi-plan06.json --candidate docs/api/openapi-plan07.json --allowlist docs/api/allowlists/plan07.json
python -m pytest apps/api/tests/experience/test_experience_api.py tests/migration/test_legacy_historical_case_quarantine.py tests/security/test_no_generic_experience_search.py -q
```

Expected: all commands exit 0 and the versioned Plan 07 artifact is committed.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/packages/shared/constants.py aus-finops-ai-copilot/apps/api/app/routers aus-finops-ai-copilot/apps/api/app/services/document_service.py aus-finops-ai-copilot/apps/api/app/services/retrieval_service.py aus-finops-ai-copilot/apps/api/app/repositories/document_repository.py aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/web/src/app/documents/page.tsx aus-finops-ai-copilot/apps/api/tests/experience aus-finops-ai-copilot/tests/migration/test_legacy_historical_case_quarantine.py aus-finops-ai-copilot/tests/security/test_no_generic_experience_search.py aus-finops-ai-copilot/docs/api
git commit -m "feat: quarantine legacy historical case retrieval"
```

## Task 21: Select Privacy, Delay, Rescan, Retention, Retrieval, and Capacity Parameters by Evaluation

**Files:**
- Create: `aus-finops-ai-copilot/evals/experience/privacy_gold_set.jsonl`
- Create: `aus-finops-ai-copilot/evals/experience/reidentification_attack_set.jsonl`
- Create: `aus-finops-ai-copilot/evals/experience/retrieval_gold_set.jsonl`
- Create: `aus-finops-ai-copilot/evals/experience/correct_no_answer_set.jsonl`
- Create: `aus-finops-ai-copilot/evals/experience/cooling_off_analysis.py`
- Create: `aus-finops-ai-copilot/evals/experience/run_privacy_eval.py`
- Create: `aus-finops-ai-copilot/evals/experience/run_retrieval_eval.py`
- Create: `aus-finops-ai-copilot/evals/experience/run_capacity_eval.py`
- Create: `aus-finops-ai-copilot/evals/experience/run_retention_analysis.py`
- Create: `aus-finops-ai-copilot/evals/experience/manifests/dev-synthetic.json`
- Create: `aus-finops-ai-copilot/evals/experience/candidate-space.schema.json`
- Create: `aus-finops-ai-copilot/evals/experience/report_schema.py`
- Create: `aus-finops-ai-copilot/evals/experience/tests/test_eval_reproducibility.py`
- Create: `aus-finops-ai-copilot/scripts/validate_evaluation_report.py`
- Create: `aus-finops-ai-copilot/docs/evals/experience-evaluation-protocol.md`

**Required report content:**

- dataset/version/provenance/governance approval and synthetic-versus-approved-real-data label;
- Plan 01 experiment protocol version/hash, source-group-safe split manifest, pre-registered candidate
  space, primary/secondary metrics, slices, hard gates, trial/interval and selection policies;
- detector/rules/NER/generator/generalization/re-ID/reranker/embedding/chunk/config hashes;
- direct-identifier recall and false positives by category/OCR pattern;
- quasi-identifier utility, residual leakage and linkage/re-identification attack outcomes;
- semantic fidelity and hard-exclusion rates;
- 7/14/30-day reopen/appeal capture and candidate availability impact;
- 30/90/180-day rescan risk-detection/cost/operational impact;
- retention/expiry candidates derived from regulatory, Legal Hold, appeal/reopen, audit and business
  requirements, without silently inventing a default duration;
- retrieval relevance, diversity, material-difference coverage, correct no-answer, tenant skew,
  latency/cost and capacity behavior;
- explicit pass/fail criteria approved by authorized business/privacy/risk stakeholders.

- [ ] **Step 1: Write reproducibility and leakage tests**

Require immutable dataset manifests and seeded source-group-safe tuning/locked-holdout/hard-security
splits under the Plan 01 protocol. The same Case, candidate snapshot or derived experience version
cannot cross tuning and holdout. Require no raw customer data in committed fixtures/reports/logs,
exact component hashes, per-trial rows, approved interval summaries and byte-stable deterministic
result manifests. Opening holdout for tuning invalidates the dataset version. A report cannot
approve itself or activate configuration.

- [ ] **Step 2: Implement privacy and attack evaluation runners**

Compare candidate deterministic rules/local NER bundles/generalization profiles and attack suites.
Do not silently choose a model or threshold. Follow the registered deterministic/stochastic trial
policy and emit per-category metrics, intervals, missing/error rows and hard-failure evidence using
redacted finding IDs only. Human privacy labels use the Plan 01 rubric, independent judgments,
agreement reporting and append-only adjudication.

- [ ] **Step 3: Implement cooling-off, rescan and retention analyses**

Evaluate only 7/14/30-day and 30/90/180-day candidates against approved historical aggregate data
or synthetic scenarios. Retention candidates must first be supplied by authorized legal/privacy/
records stakeholders, then checked against Hold, appeal, audit and deletion requirements. Output
trade-offs and one proposed candidate per policy; no authorized candidates/data means no proposal,
no automated purge and feature activation remains blocked where the configuration requires it.

- [ ] **Step 4: Implement retrieval and capacity evaluation**

Sweep explicitly enumerated Dense/BM25 Top-K, RRF, HNSW/BM25, reranker cutoff, diversity,
no-answer and quota candidates from an experiment manifest. Reject a configuration that improves
average relevance by failing tenant isolation, privacy, no-answer, skew or hard latency/resource
limits.

- [ ] **Step 5: Run evaluation unit tests and synthetic smoke suite**

```powershell
python -m pytest evals/experience/tests/test_eval_reproducibility.py -q
python evals/experience/run_privacy_eval.py --manifest evals/experience/manifests/dev-synthetic.json --output build/evals/experience/privacy-dev.json
python evals/experience/run_retrieval_eval.py --manifest evals/experience/manifests/dev-synthetic.json --output build/evals/experience/retrieval-dev.json
python evals/experience/run_capacity_eval.py --manifest evals/experience/manifests/dev-synthetic.json --output build/evals/experience/capacity-dev.json
python evals/experience/run_retention_analysis.py --manifest evals/experience/manifests/dev-synthetic.json --output build/evals/experience/retention-dev.json
```

Expected: unit tests pass; synthetic reports are valid but explicitly `not_approved_for_activation`.

- [ ] **Step 6: Stop for approval of the real-data experiment candidate space**

Before any locked holdout or governed aggregate is opened, present the exact privacy detector/NER/
generalization/re-identification, delay/rescan, retention-policy, retrieval and quota candidates;
dataset governance/split/protocol hashes; primary/secondary metrics; hard gates; trial/interval,
cost/resource and stop/tie policies. Retention candidates must already carry authorized legal/
privacy/records provenance. User/stakeholder approval creates a bounded external experiment
manifest; it permits evaluation only, not publication or tenant enablement.

- [ ] **Step 7: Execute governed real-data/aggregate candidates without activation**

```powershell
python evals/experience/run_privacy_eval.py --manifest "$env:APPROVED_EXPERIENCE_EXPERIMENT_MANIFEST" --output build/evals/experience/privacy-approved-data.json
python evals/experience/run_retrieval_eval.py --manifest "$env:APPROVED_EXPERIENCE_EXPERIMENT_MANIFEST" --output build/evals/experience/retrieval-approved-data.json
python evals/experience/run_capacity_eval.py --manifest "$env:APPROVED_EXPERIENCE_EXPERIMENT_MANIFEST" --output build/evals/experience/capacity-approved-data.json
python evals/experience/run_retention_analysis.py --manifest "$env:APPROVED_EXPERIENCE_EXPERIMENT_MANIFEST" --output build/evals/experience/retention-approved-data.json
```

Expected: every approved candidate produces a signed report or explicit error. Runners cannot
expand candidates after holdout, select a policy, create a tenant feature configuration or publish
an experience record.

- [ ] **Step 8: Stop for human approval of real parameter reports**

Present the versioned reports and proposed direct/quasi-identifier policies, local NER bundle,
re-identification thresholds, cooling delay, rescan cadence, retrieval parameters and tenant
capacity. Record approved parameter candidates without creating an enabled tenant feature
configuration. Authorized reviewer/user approval here is necessary but not sufficient; Plan 09
must still validate the aggregate evidence and receive explicit controlled-enablement approval.

- [ ] **Step 9: Verify an approved report can be cryptographically bound**

```powershell
python scripts/validate_evaluation_report.py --schema evals/experience/report_schema.py --report "$env:APPROVED_EXPERIENCE_REPORT"
python -m pytest apps/api/tests/experience/test_tenant_experience_configuration.py -q
```

Expected: report schema/signatures/hashes pass and configuration tests prove exact binding.

- [ ] **Step 10: Commit**

```powershell
git add aus-finops-ai-copilot/evals/experience aus-finops-ai-copilot/scripts/validate_evaluation_report.py aus-finops-ai-copilot/docs/evals/experience-evaluation-protocol.md
git commit -m "test: add governed experience evaluations"
```

Do not commit production/customer datasets, private reviewer support artifacts, secrets or ordinary
`build/evals` outputs.

## Task 22: Run the Plan 07 Security, Reliability, Migration, and End-to-End Gate

**Files:**
- Create: `aus-finops-ai-copilot/tests/e2e/test_historical_experience_lifecycle.py`
- Create: `aus-finops-ai-copilot/tests/e2e/test_historical_experience_agent_use.py`
- Create: `aus-finops-ai-copilot/tests/reliability/test_experience_worker_recovery.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_data_leakage.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_tenant_isolation.py`
- Create: `aus-finops-ai-copilot/tests/security/test_experience_hard_boundaries.py`
- Create: `aus-finops-ai-copilot/scripts/verify_plan07.py`
- Create: `aus-finops-ai-copilot/docs/operations/historical-experience-runbook.md`
- Create: `aus-finops-ai-copilot/docs/migration/plan07-historical-case-quarantine.md`
- Create: `aus-finops-ai-copilot/docs/reports/plan07-verification-template.md`

- [ ] **Step 1: Write the full lifecycle E2E**

Formal close → approved delay → due eligibility recheck → minimized snapshot → hybrid privacy
pipeline → deletion proof → privacy review → different knowledge review → atomic chunks/jobs/outbox
→ Milvus lease/upsert/Strong readback/reconcile → published → Q&A/Draft retrieval → usage/adoption
→ Compliance inspection. Assert no source ID/customer data at every boundary.

- [ ] **Step 2: Write negative security E2E**

Cover cross-tenant access, raw/legacy Case search, wrong Agent tool use, reviewer self-approval,
System Admin content access, High/Critical review attempt, stale approval/hash, prompt injection,
Milvus stale/wrong-tenant/hash candidate, experience-as-Evidence/Citation, desired-outcome search,
unapproved export details and source re-identification.

- [ ] **Step 3: Write reliability and governance E2E**

Cover duplicate Outbox/Celery delivery, worker crash at every durable boundary, expired lease,
KMS/model/Milvus/Redis/PostgreSQL failure, partial index, Alias rebuild, feature Kill Switch,
reopen/appeal, rescan overdue/failure, suspend/withdraw, Milvus delete delay and impacted Draft
approval invalidation.

- [ ] **Step 4: Write migration rehearsal**

Clone a production-shaped development snapshot with synthetic legacy `historical_case` rows,
upgrade twice, prove quarantine and no conversion/indexing, validate API `410`, rebuild caches,
run forward-fix rehearsal and record counts/hashes. Do not claim a production cutover.

- [ ] **Step 5: Implement the aggregate verifier**

`verify_plan07.py` runs migration checks, unit/integration/security/E2E groups, OpenAPI comparison,
legacy-path scan, prohibited-field/log scan, Milvus reconciliation and synthetic evaluation schema
checks. It exits non-zero on skip, missing service, stale artifact or unapproved activation.

- [ ] **Step 6: Run the Plan 07 gate**

```powershell
python scripts/verify_plan07.py
python -m pytest apps/api/tests/experience apps/worker/tests/experience apps/milvus_worker/tests packages/privacy/tests packages/retrieval/tests tests/agent_harness tests/agents tests/security tests/integration tests/reliability tests/e2e -q
python -m ruff check .
python -m mypy apps/api/app apps/worker/worker packages
```

Expected: all commands exit 0; no required Plan 07 test is skipped. The development feature remains
off unless Task 21 reports, Task 19 approvals, and Plan 09 aggregate controlled enablement all
exist.

- [ ] **Step 7: Complete operational and verification records**

Document candidate backlog, privacy hard-block response, pseudonym cleanup, reviewer separation,
rescan overdue response, Kill Switch, Milvus reconciliation/rebuild, suspend/withdraw, Draft
invalidation and forward-fix procedures. Record commands, exact outputs, configuration/report
hashes, remaining risks and explicitly deferred production migration/topology.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/tests/e2e aus-finops-ai-copilot/tests/reliability aus-finops-ai-copilot/tests/security aus-finops-ai-copilot/scripts/verify_plan07.py aus-finops-ai-copilot/docs/operations/historical-experience-runbook.md aus-finops-ai-copilot/docs/migration/plan07-historical-case-quarantine.md aus-finops-ai-copilot/docs/reports/plan07-verification-template.md
git commit -m "test: verify governed historical experience lifecycle"
```

---

## Plan 07 Completion Gate

Plan 07 is complete only when:

- every Task 1–22 test and aggregate verification command actually passes with recorded output;
- no skipped/fake Provider is used to claim privacy, Model Gateway, KMS, Milvus or approval success;
- the exact local privacy detector/model and all numerical policies are traceable to an approved
  Task 21 report, or the tenant feature remains disabled;
- privacy and knowledge approvals bind different natural people and the exact immutable version;
- temporary pseudonym mappings are proven deleted before human review;
- PostgreSQL remains business truth and Milvus remains a rebuildable, reconciled projection;
- Q&A/Draft are the only search consumers and every used item is recorded;
- experience never becomes Evidence, policy, Citation, external customer example, training data or
  LangGraph Store memory;
- legacy `historical_case` is quarantined from upload, indexing and retrieval;
- suspend/withdraw/rescan failures immediately stop retrieval and invalidate impacted Draft
  approvals;
- Plan 08 receives only the governed review/config/reference APIs, and future production rollout
  remains a separately designed and approved project.
