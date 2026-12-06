# Policy Knowledge and Milvus Hybrid Retrieval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

Repository collaboration rules override the recommendation above: do not use subagents unless the
user explicitly approves them. Do not begin execution until the user has approved this plan, all
nine plans, and the final cross-plan review.

**Goal:** Build approved tenant-policy and official-snapshot lifecycles, activate the three
authoritative Milvus retrieval domains through evaluated versioned Collections, and deliver
PostgreSQL-validated Retrieval Bundles plus bounded Context Builder hydration without retaining raw
queries or silently falling back to pgvector.

**Architecture:** Tenant policies and official snapshots pass the Plan 03 file-safety,
Parent/Child, durable index-job, Strong-readback, and source-reconciliation path, while PostgreSQL
keeps approval, activation, applicability, source version, Bundle, and Alias governance truth.
Domain-specific Retrieval Services build server-owned Milvus filters, execute Dense HNSW plus
built-in BM25 Sparse and native RRF under Strong consistency, validate every candidate against
PostgreSQL, expand Parent/neighbors, apply an external Cross-Encoder and deterministic
coverage/diversity checks, then persist a reference-only Retrieval Bundle. Context Builder
revalidates Bundle references and temporarily hydrates authoritative PostgreSQL text for Plan 05.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 async, Alembic, PostgreSQL 16,
Redis/Celery, PyMilvus and Milvus Standalone, Plan 03 Milvus Worker and file-safety pipeline,
HMAC-SHA-256 with Plan 01 key management, an evaluated external Cross-Encoder adapter, Next.js,
pytest/pytest-asyncio, Playwright, and Docker Compose.

## Global Constraints

- Run Python, Alembic, Docker, npm, and test commands from `aus-finops-ai-copilot/` unless a task
  explicitly says otherwise. Run Git commands whose pathspec starts with `aus-finops-ai-copilot/`
  from the workspace root; switch directories explicitly instead of relying on an implicit cwd.
- Plans 01–03 are mandatory dependencies. Reuse their `AuthorizedActor`, explicit permission
  policy, four-eyes approval, Audit Service, versioned configuration, Kill Switch, Outbox,
  file-safety pipeline, authoritative source/page/Parent/Child model, `search_index_jobs`, Milvus
  Worker, Strong verification, and Evidence Service. Do not create competing mechanisms.
- Current work targets the isolated development environment only. Production Milvus Cluster,
  production migration, traffic cutover, disaster recovery, and rollback topology remain
  separately designed and approved work.
- PostgreSQL is business truth for policy/snapshot status, source versions, authoritative text,
  Parent/Child relationships, approvals, activation, Bundle records, configuration, Collection
  health, and Alias approvals. Milvus contains only rebuildable retrieval projections.
- Milvus is the only target active Retrieval Provider. The pgvector/`pg_trgm` implementation is a
  frozen, read-only evaluation baseline until the measured cutover; its candidates are never merged
  with Milvus candidates and it is never a runtime fallback.
- The stable Aliases are `case_attachment_chunks`, `tenant_policy_chunks`,
  `official_policy_chunks`, and later `tenant_experience_chunks`. This plan makes only the first
  three eligible for governed technical Alias activation and records candidate readiness; it does
  not enable ordinary development retrieval. Plan 07 owns the fourth Alias family and Plan 09 owns
  final controlled development enablement.
- Every physical Collection uses an explicit schema, disables dynamic fields, records schema and
  configuration versions, and uses Strong consistency. `tenant_id` is a Partition Key for Case
  attachments and tenant policies; Case attachment searches also require trusted `case_id`.
- Retrieval Service uses `svc_retrieval_service` with `milvus_retrieval_reader` Search + Query.
  Milvus Worker retains `svc_milvus_worker` with Upsert/Delete/key-only Query and no Search.
  Collection administration uses `svc_milvus_collection_admin`. Agent, frontend, Dispatcher, and
  ordinary ingestion workers receive no Milvus credentials.
- Knowledge Manager uploads a tenant policy; a different human Compliance Reviewer approves it.
  Approval and activation are separate. An approved new version is not searchable until staged
  indexing, Strong readback, source reconciliation, searchable verification, and PostgreSQL
  current-version activation finish. The old active version serves until the atomic switch.
- Legacy `policy`, `product_terms`, and `manual` documents migrate as
  `legacy_reference/quarantined`; they are not automatically processed, approved, or indexed.
- Official source allowlists are managed through a System Administrator UI. Each immutable allowlist
  version includes one exact HTTPS `entrypoint_url` within its approved origin/path prefixes;
  background sync never infers a discovery URL. Add, change, and re-enable require two different
  human System Administrators; one authorized administrator may suspend immediately. Allowlist
  authority grants no policy or Case-body read permission.
- A global, versioned Official Authority Scope maps `product_area + jurisdiction` to explicit
  official `source_id` values. Knowledge Manager proposes a scope version and a different
  Compliance Reviewer approves it. Policy retrieval uses only those sources' current
  `approved + active` snapshots; absent scope is a typed policy gap, never an all-authority fallback.
- Official sources, snapshots, authoritative source versions/pages/chunks/relations, index manifests,
  `search_index_jobs`, Strong readback/reconciliation records, and their Outbox Events belong to a
  `platform` scope with `tenant_id=NULL`. A tenant scope requires non-null `tenant_id`; no fake
  technical or customer tenant may represent official knowledge. This ownership model does not widen
  access: retrieval remains constrained by trusted Case scope, the approved Authority Scope exact
  source IDs, applicability, lifecycle checks, and PostgreSQL final validation.
- An official sync with the same content hash creates only an immutable sync receipt. Any changed
  official content requires human Compliance Reviewer approval in V1. The auto-approval policy
  interface exists but always returns `MANUAL_REVIEW_REQUIRED` until a separately evaluated,
  versioned policy is approved.
- Runtime Agents cannot browse the internet. Only the background `PolicySourceProvider` may fetch
  an approved HTTPS allowlist target with SSRF, redirect, DNS/IP, content type, size, timeout, and
  file-safety enforcement. It never accepts an Agent- or query-supplied URL.
- The legacy public `POST /retrieval/search` returns `410 Gone`. Runtime retrieval is available
  only through domain-specific service contracts that receive trusted scope from the Plan 05 Tool
  Gateway. Evaluation uses an internal command and isolated service identity.
- Milvus returns candidate IDs, scores, and minimal scalars. PostgreSQL must reject wrong
  tenant/Case/status/source/current version/hash/effective date/config/visibility candidates before
  any text reaches a reranker or Context Builder.
- Milvus `search_text` never becomes Agent context. Context Builder hydrates PostgreSQL
  `canonical_text`, performs a second current authorization/status/version/date/hash validation,
  and marks all document text as untrusted data.
- Retrieval Bundle, Run State, checkpoint, ordinary logs, metrics, and traces do not store raw or
  rewritten query text. Bundle stores per-tenant HMAC input/Attempt fingerprints, a structured
  request signature, Attempt parentage, no-text reason codes, candidate/selection references,
  score availability, and configuration/Collection versions.
- V1 has no cross-request semantic cache. Identical request signatures cannot skip PostgreSQL
  validation. Query text exists only in bounded memory for the active retrieval call.
- Policy retrieval is limited to two Attempts: the original structured issue query and at most one
  controlled gap-directed rewrite. Exhaustion produces a typed `policy_gap`; it never triggers
  unbounded search or an LLM guess.
- Specific LLM, embedding, and reranker models; Child/Parent sizes; overlap; Dense/BM25 Top-K; RRF
  `k`; HNSW/BM25 parameters; reranker candidate count/cutoff; token budgets; batch/concurrency/
  timeout; performance SLO; and business quality thresholds are not selected in this plan.
  Candidate configurations are evaluated against a versioned Gold Set, frozen baseline, capacity
  tests, hard security tests, and business UAT before activation.
- All retrieval candidates and reports bind the Plan 01 cross-plan experiment protocol. Candidate
  space, source-group splits, metrics, stopping and tie-break rules are fixed before locked-holdout
  evaluation; viewing holdout results cannot be followed by silent parameter expansion.
- Dense/BM25 route scores are recorded only when the locked Milvus/PyMilvus version exposes them
  from the actual hybrid request, or in separately labelled diagnostic evaluation runs. Missing
  scores use explicit `not_exposed` or `not_collected`, never fabricated numbers.
- Alias activation requires two different human Knowledge Managers with explicit Collection
  activation permission. `svc_milvus_collection_admin` executes only after immutable reconciliation,
  Gold Set, hard-security, configuration, and approval records all pass. No human may override a
  failed hard gate.
- Ordinary logs never contain policy/attachment text, raw query, Prompt, Tool output, vector,
  filename, or unnecessary PII. Metrics avoid tenant/Case/Run IDs as labels.

## Execution Conventions

- Run all `python`, `alembic`, `docker compose`, Node, and Playwright commands from
  `C:\Users\Admin（无密码）\Documents\au_case\aus-finops-ai-copilot`.
- Run `git add` and `git commit` commands from
  `C:\Users\Admin（无密码）\Documents\au_case`.
- Paths marked `Modify` may be created by an approved dependency plan or an earlier task in this
  plan. Before execution, verify that dependency commits are present and update this plan if a
  symbol moved; do not silently substitute a different boundary.
- Task commits are proposed review boundaries only. Stage only listed files and preserve unrelated
  user changes.

---

## Confirmed Plan 04 Decisions

The user confirmed these decisions on 2026-07-29 and 2026-07-30:

1. Alias activation uses two different Knowledge Managers; Collection Admin only executes.
2. Official source allowlists are managed by System Administrators in a controlled UI. Add/change/
   re-enable requires two different System Administrators; one may suspend immediately.
3. Same-hash official syncs create receipts only. Any changed official body requires Compliance
   Reviewer approval in V1; auto-approval is disabled.
4. Legacy policy-class documents become `legacy_reference/quarantined` and require explicit
   Knowledge Manager reprocessing plus new approval.
5. Legacy `POST /retrieval/search` returns `410 Gone`; there is no ordinary frontend generic vector
   search.
6. Human approval and technical activation are separate states; old active policy versions remain
   available until verified new-version activation.
7. Retrieval Bundles store no raw or rewritten queries. They store HMAC fingerprints, structured
   request signatures, Attempt provenance, and reference-only results. V1 has no cross-request
   semantic cache.

## Current-State Evidence and Migration Gaps

- `RetrievalService.search()` embeds queries with a hard-coded OpenAI path, concurrently queries
  pgvector and `pg_trgm`, applies application RRF with `_RRF_K=60`, accepts client Top-K and broad
  filters, returns legacy Chunk text directly, and has no PostgreSQL post-Milvus validation.
- The old service logs `query_preview`, tenant ID, and persists complete raw query text in
  `retrieval_logs`, contrary to the target privacy boundary.
- `Chunk` hard-codes a 1536-dimensional pgvector column and falls back to SQL text if pgvector is
  unavailable, which can conceal a misconfigured retrieval dependency.
- `ChunkRepository.vector_search()` and `keyword_search()` are the active read path; no Milvus read
  provider, Strong hybrid search, native RRF, Cross-Encoder, Parent expansion, or coverage checks
  exist.
- `POST /retrieval/search` accepts `document_types`, `product_area`, `top_k`, and `case_id` from the
  browser under the legacy `operator` role. It is a migration gap and must not be wrapped around
  Milvus.
- `Document` conflates policy, product terms, historical cases, templates, and manuals in a generic
  table. `DocumentVersion.status` and `Document.current_version_id` do not implement approval,
  activation, applicability, four-eyes review, or append-only version switching.
- `DocumentService.upload_document()` reads the entire file into API memory, writes a key containing
  the original filename, directly sends a Celery task with trusted-looking metadata, and marks queue
  failure by mutating the generic document row. Plan 03 supersedes this ingestion pattern.
- Existing policy-like documents have no new file-safety proof or valid reviewer approval record.
- There is no official source allowlist, SSRF-safe provider, immutable sync receipt, snapshot diff,
  manual snapshot approval, or background sync work truth.
- There is no `tenant_policy_chunks` or `official_policy_chunks` managed schema in code.
- There is no Retrieval Bundle; `RetrievalLog` stores raw query and mutable JSON score maps rather
  than append-only candidate/selection/validation records.
- Existing evaluation data contains 20 synthetic complaint classification cases, not an annotated
  retrieval Gold Set. Existing metrics do not measure Recall@K, Precision@K, MRR, nDCG, correct
  no-answer, source/version/date accuracy, tenant isolation, Prompt Injection, OCR, latency, or cost.

## Target Shared Contracts

Create `packages/schemas/policy_types.py`:

```python
from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PolicyCorpusKind(StrEnum):
    TENANT_POLICY = "tenant_policy"
    OFFICIAL_POLICY = "official_policy"


class PolicyApprovalStatus(StrEnum):
    NOT_SUBMITTED = "not_submitted"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class PolicyActivationStatus(StrEnum):
    LEGACY_REFERENCE = "legacy_reference"
    QUARANTINED = "quarantined"
    PROCESSING = "processing"
    PENDING_REVIEW = "pending_review"
    PENDING_INDEX = "pending_index"
    ACTIVE = "active"
    ACTIVATION_FAILED = "activation_failed"
    SUSPENDED = "suspended"
    WITHDRAWN = "withdrawn"
    SUPERSEDED = "superseded"


class OfficialSourceStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REJECTED = "rejected"


class OfficialSnapshotDecision(StrEnum):
    MANUAL_REVIEW_REQUIRED = "manual_review_required"
    APPROVED = "approved"
    REJECTED = "rejected"


class PolicyApplicability(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    product_area: str
    jurisdiction: str
    effective_from: date
    effective_to: date | None = None


class PolicyVersionRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    policy_id: UUID
    source_id: UUID
    source_version_id: UUID
    approval_status: PolicyApprovalStatus
    activation_status: PolicyActivationStatus
    applicability: PolicyApplicability
    version: int = Field(ge=1)


class OfficialSnapshotRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot_id: UUID
    source_id: UUID
    source_version_id: UUID
    authority: str
    jurisdiction: str
    snapshot_version: int = Field(ge=1)
    effective_from: date
    effective_to: date | None = None
    approval_status: PolicyApprovalStatus
    activation_status: PolicyActivationStatus
    version: int = Field(ge=1)


class ClaimedOfficialSyncJob(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    sync_job_id: UUID
    source_id: UUID
    source_config_version: str
    lease_owner: str
    lease_token: UUID
    lease_expires_at: datetime
    attempt_number: int = Field(ge=1)


class SyncClaimRejected(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    sync_job_id: UUID
    reason: Literal[
        "not_found",
        "already_claimed",
        "cancelled",
        "terminal",
        "stale_version",
    ]
```

Create `packages/schemas/retrieval_types.py`:

```python
from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RetrievalDomain(StrEnum):
    CASE_ATTACHMENT = "case_attachment"
    TENANT_POLICY = "tenant_policy"
    OFFICIAL_POLICY = "official_policy"


class RetrievalPurpose(StrEnum):
    CASE_FACT_TARGETED_CHECK = "case_fact_targeted_check"
    CASE_QA = "case_qa"
    POLICY_ISSUE = "policy_issue"


class ScoreAvailability(StrEnum):
    VALUE = "value"
    NOT_EXPOSED = "not_exposed"
    NOT_COLLECTED = "not_collected"


class ScoreObservation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    availability: ScoreAvailability
    value: float | None = None

    @model_validator(mode="after")
    def value_matches_availability(self) -> "ScoreObservation":
        if (self.availability is ScoreAvailability.VALUE) != (self.value is not None):
            raise ValueError("score value must exist only for availability=value")
        return self


class TrustedRetrievalScope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    tenant_id: UUID
    case_id: UUID
    run_id: UUID
    turn_id: UUID
    actor_id: UUID
    agent_name: str
    tool_name: str
    allowed_domains: frozenset[RetrievalDomain]
    authorization_policy_version: str


class PolicyIssueQuery(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    issue_id: UUID
    query_text: str = Field(min_length=1)
    product_area: str
    jurisdiction: str
    applicability_date: date
    attempt_number: Literal[1, 2]
    parent_attempt_id: UUID | None = None
    rewrite_reason_code: str | None = None

    @model_validator(mode="after")
    def attempt_provenance_is_complete(self) -> "PolicyIssueQuery":
        if self.attempt_number == 1:
            if self.parent_attempt_id is not None or self.rewrite_reason_code is not None:
                raise ValueError("attempt 1 cannot have rewrite provenance")
        elif self.parent_attempt_id is None or self.rewrite_reason_code is None:
            raise ValueError("attempt 2 requires parent_attempt_id and rewrite_reason_code")
        return self


class HybridCandidateRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    entity_id: str
    chunk_id: UUID
    parent_chunk_id: UUID
    source_id: UUID
    source_version_id: UUID
    content_hash: str
    domain: RetrievalDomain
    fused_rank: int = Field(ge=1)
    fused_score: ScoreObservation
    dense_score: ScoreObservation
    bm25_score: ScoreObservation
    physical_collection: str
    embedding_config_version: str
    retrieval_config_version: str


class CandidateDropReason(StrEnum):
    WRONG_TENANT = "wrong_tenant"
    WRONG_CASE = "wrong_case"
    SOURCE_NOT_CURRENT = "source_not_current"
    SOURCE_NOT_ACTIVE = "source_not_active"
    NOT_APPROVED = "not_approved"
    DATE_NOT_APPLICABLE = "date_not_applicable"
    HASH_MISMATCH = "hash_mismatch"
    CONFIG_MISMATCH = "config_mismatch"
    NOT_SEARCHABLE = "not_searchable"
    NOT_FOUND = "not_found"


class ValidatedCandidateRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate: HybridCandidateRef
    canonical_chunk_id: UUID
    validation_version: int = Field(ge=1)


class RetrievalGapCode(StrEnum):
    NO_CANDIDATES = "no_candidates"
    INSUFFICIENT_COVERAGE = "insufficient_coverage"
    MISSING_APPLICABLE_POLICY = "missing_applicable_policy"
    OFFICIAL_INTERNAL_CONFLICT = "official_internal_conflict"
    REQUIRED_DOMAIN_UNAVAILABLE = "required_domain_unavailable"
    ATTEMPT_BUDGET_EXHAUSTED = "attempt_budget_exhausted"


class SearchCollectionFamily(StrEnum):
    CASE_ATTACHMENT_CHUNKS = "case_attachment_chunks"
    TENANT_POLICY_CHUNKS = "tenant_policy_chunks"
    OFFICIAL_POLICY_CHUNKS = "official_policy_chunks"
    TENANT_EXPERIENCE_CHUNKS = "tenant_experience_chunks"


class AliasActivationStatus(StrEnum):
    PENDING_SECOND_APPROVAL = "pending_second_approval"
    APPROVED = "approved"
    EXECUTED = "executed"
    REJECTED = "rejected"
    FAILED = "failed"


class SearchCollectionFamilyState(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    family: SearchCollectionFamily
    current_version_id: UUID | None
    current_physical_collection: str | None
    state_version: int = Field(ge=1)


class AliasActivation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    activation_id: UUID
    family: SearchCollectionFamily
    candidate_version_id: UUID
    expected_current_version_id: UUID | None
    first_approver_user_id: UUID
    second_approver_user_id: UUID | None
    hard_gate_snapshot_hash: str
    status: AliasActivationStatus
    version: int = Field(ge=1)


class AliasActivationReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    activation_id: UUID
    family: SearchCollectionFamily
    previous_physical_collection: str | None
    current_physical_collection: str
    executed_at: datetime
    integrity_hash: str
```

Create `packages/schemas/retrieval_bundle_types.py`:

```python
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.retrieval_types import RetrievalDomain, RetrievalPurpose


class QueryAttemptKind(StrEnum):
    ORIGINAL = "original"
    CONTROLLED_REWRITE = "controlled_rewrite"


class RetrievalAttemptRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    attempt_id: UUID
    kind: QueryAttemptKind
    attempt_number: Literal[1, 2]
    parent_attempt_id: UUID | None
    query_fingerprint: str
    fingerprint_key_version: str
    canonicalization_version: str
    rewrite_reason_code: str | None

    @model_validator(mode="after")
    def attempt_provenance_is_complete(self) -> "RetrievalAttemptRef":
        if self.attempt_number == 1:
            if self.kind is not QueryAttemptKind.ORIGINAL:
                raise ValueError("attempt 1 must be original")
            if self.parent_attempt_id is not None or self.rewrite_reason_code is not None:
                raise ValueError("attempt 1 cannot have rewrite provenance")
        else:
            if self.kind is not QueryAttemptKind.CONTROLLED_REWRITE:
                raise ValueError("attempt 2 must be a controlled rewrite")
            if self.parent_attempt_id is None or self.rewrite_reason_code is None:
                raise ValueError("attempt 2 requires parent and reason")
        return self


class RetrievalBundleRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    bundle_id: UUID
    tenant_id: UUID
    case_id: UUID
    run_id: UUID
    turn_id: UUID
    purpose: RetrievalPurpose
    input_fingerprint: str
    request_signature: str
    attempts: tuple[RetrievalAttemptRef, ...]
    selected_chunk_ids: tuple[UUID, ...]
    embedding_config_version: str
    retrieval_config_version: str
    integrity_hash: str


class BundleHydrationSelection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    selection_id: UUID
    child_chunk_id: UUID
    parent_chunk_id: UUID
    neighbor_chunk_ids: tuple[UUID, ...]
    source_id: UUID
    source_version_id: UUID
    content_hash: str
    domain: RetrievalDomain
    citation_ref: str
    selection_order: int = Field(ge=1)


class BundleHydrationProjection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    bundle: RetrievalBundleRef
    selections: tuple[BundleHydrationSelection, ...]
    finalized: bool


class ContextSection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source_id: UUID
    source_version_id: UUID
    child_chunk_id: UUID
    parent_chunk_id: UUID
    domain: RetrievalDomain
    untrusted_canonical_text: str
    locator: dict[str, object]
    citation_ref: str
    token_count: int = Field(ge=0)


class HydratedRetrievalContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    bundle_id: UUID
    sections: tuple[ContextSection, ...]
    total_tokens: int = Field(ge=0)
    omitted_chunk_ids: tuple[UUID, ...]
    hydration_integrity_hash: str
```

Create the supporting strict DTOs in `packages/schemas/retrieval_types.py` and
`packages/schemas/retrieval_bundle_types.py`:

```python
class CaseAttachmentQuery(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    query_text: str = Field(min_length=1)


type DomainRetrievalRequest = PolicyIssueQuery | CaseAttachmentQuery


class RetrievalExecutionConfigRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    embedding_config_version: str
    retrieval_config_version: str
    reranker_config_version: str
    schema_version: str
    physical_collections: dict[RetrievalDomain, str]


class RetrievalExecutionConfig(RetrievalExecutionConfigRef):
    dense_limit: int = Field(ge=1)
    bm25_limit: int = Field(ge=1)
    fused_limit: int = Field(ge=1)
    rrf_k: int = Field(ge=1)
    rerank_limit: int = Field(ge=1)
    reranker_cutoff: float
    request_timeout_ms: int = Field(ge=1)
    context_token_limit: int = Field(ge=1)


class QueryFingerprint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    digest: str
    key_version: str
    canonicalization_version: str


class FingerprintSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    input_fingerprint: QueryFingerprint
    request_signature: str


class TrustedFilterSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    domain: RetrievalDomain
    tenant_id: UUID | None
    case_id: UUID | None
    product_area: str | None
    jurisdiction: str | None
    applicability_date: date | None


class TrustedMilvusFilter(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    domain: RetrievalDomain
    expression: str
    summary: TrustedFilterSummary


class CandidateValidationRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    entity_id: str
    accepted: bool
    drop_reason: CandidateDropReason | None
    authoritative_source_version_id: UUID | None
    authoritative_content_hash: str | None


class CandidateValidationBatch(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    accepted: tuple[ValidatedCandidateRef, ...]
    records: tuple[CandidateValidationRecord, ...]
    drop_counts: dict[CandidateDropReason, int]


class ContextTokenBudget(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    maximum_tokens: int = Field(ge=1)
    tokenizer_version: str
```

Create rerank/coverage DTOs in `packages/retrieval/contracts.py`:

```python
class RerankCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    chunk_id: UUID
    query_text: str
    untrusted_canonical_text: str
    validated_fused_rank: int = Field(ge=1)


class RerankScore(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    chunk_id: UUID
    score: float


class RerankerConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    provider: str
    model_id: str
    config_version: str
    candidate_limit: int = Field(ge=1)
    cutoff: float
    timeout_ms: int = Field(ge=1)


class ExpansionConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    config_version: str
    neighbor_limit_per_side: int = Field(ge=0)
    token_limit: int = Field(ge=1)


class ExpandedCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    validated: ValidatedCandidateRef
    parent_chunk_id: UUID
    neighbor_chunk_ids: tuple[UUID, ...]
    untrusted_canonical_text: str
    locator: dict[str, object]
    estimated_tokens: int = Field(ge=0)


class RetrievalExecutionResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    bundle_id: UUID
    selected_chunk_ids: tuple[UUID, ...]
    gap_codes: tuple[RetrievalGapCode, ...]
    attempt_number: Literal[1, 2]
    complete: bool
```

Create official fetch DTOs in `packages/policy_sources/contracts.py`:

```python
class ApprovedOfficialSource(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source_id: UUID
    config_version: str
    https_origin: str
    path_prefixes: tuple[str, ...]
    expected_content_types: tuple[str, ...]


class ConditionalFetchHeaders(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    etag_fingerprint: str | None = None
    last_modified: datetime | None = None


class OfficialFetchLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    maximum_bytes: int = Field(ge=1)
    connect_timeout_ms: int = Field(ge=1)
    total_timeout_ms: int = Field(ge=1)
    maximum_redirects: int = Field(ge=0)
```

## Planned File Structure

```text
packages/schemas/
  policy_types.py
  retrieval_types.py
  retrieval_bundle_types.py

packages/policy_sources/
  contracts.py
  http_provider.py
  ssrf_policy.py
  snapshot_diff.py

packages/retrieval/
  contracts.py
  filters.py
  fingerprints.py
  milvus/hybrid_reader.py
  validation.py
  expansion.py
  reranker.py
  coverage.py
  context_builder.py

packages/evaluation/retrieval/
  contracts.py
  dataset.py
  metrics.py
  runner.py
  report.py

apps/api/app/domain/policy/
  state_machines.py
  approval_rules.py

apps/api/app/models/
  policy.py
  official_source.py
  retrieval_bundle.py
  search_collection.py

apps/api/app/repositories/
  policy_repository.py
  official_source_repository.py
  retrieval_bundle_repository.py
  search_collection_repository.py

apps/api/app/services/
  tenant_policy_service.py
  official_source_admin_service.py
  official_snapshot_service.py
  policy_activation_service.py
  domain_retrieval_service.py
  retrieval_bundle_service.py
  search_collection_admin_service.py

apps/worker/worker/policy/
  sync_runner.py
  tasks.py
  watchdog.py

apps/web/src/app/admin/official-sources/
  page.tsx

scripts/retrieval/
  freeze_pgvector_baseline.py
  run_gold_set.py
  build_candidate_collection.py
  request_alias_activation.py
```

### Task 1: Define policy, retrieval, Bundle, and permission contracts

**Files:**
- Create: `aus-finops-ai-copilot/packages/schemas/policy_types.py`
- Create: `aus-finops-ai-copilot/packages/schemas/retrieval_types.py`
- Create: `aus-finops-ai-copilot/packages/schemas/retrieval_bundle_types.py`
- Modify: `aus-finops-ai-copilot/packages/schemas/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/policy/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/policy/state_machines.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/policy/approval_rules.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/security/permissions.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/security/policy.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/policy/test_policy_contracts.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/retrieval/test_retrieval_contracts.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_policy_retrieval_permissions.py`

**Interfaces:**
- Consumes: Plan 01 `AuthorizedActor`, `HumanRole`, direct permission policy, and Plan 03 source,
  index, and quality types.
- Produces: the exact shared types above, legal policy state transitions, approval/activation
  invariants, and permission constants used by Tasks 2–21.

Add these permissions:

```text
policy.reprocess_legacy
official_source.read_metadata
official_source.propose
official_source.approve
official_source.suspend
official_snapshot.read
official_snapshot.review
retrieval.execute_case_attachment
retrieval.execute_policy
retrieval.bundle.read
search_collection.read
search_collection.propose_activation
search_collection.approve_activation
search_collection.execute_activation
```

- [ ] **Step 1: Write the policy state tests**

Test separate approval/activation, same-user policy upload/approval denial, active-old-version
preservation, suspended/withdrawn immediate exclusion, legacy reprocess requirement, official
same-hash receipt behavior, and auto-approval returning `MANUAL_REVIEW_REQUIRED`.

- [ ] **Step 2: Write strict retrieval DTO tests**

Test extra-field rejection, score availability/value pairing, Attempt 1 parent/rewrite constraints,
Attempt 2 required parent/reason, exactly trusted domains, and the absence of raw-query fields from
`RetrievalBundleRef`.

- [ ] **Step 3: Write permission-matrix tests**

Assert Knowledge Manager policy upload/reprocess and Collection activation permissions are explicit;
two different Knowledge Managers are required for Alias activation; Compliance Reviewer can review
policy/snapshots but cannot execute an Alias; System Administrator can manage source metadata but
cannot read policy/Case body by default; two different System Administrators are required for
allowlist add/change/re-enable; one can suspend; Service Accounts cannot approve.

- [ ] **Step 4: Run focused tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/policy/test_policy_contracts.py apps/api/tests/retrieval/test_retrieval_contracts.py apps/api/tests/security/test_policy_retrieval_permissions.py -q
```

Expected: FAIL during collection because the new types and permissions do not exist.

- [ ] **Step 5: Implement the shared types and deterministic transition maps**

Implement the exact contracts in this plan. `transition_policy_activation()` accepts current state,
target state, source-version identity, and reason code. It rejects `PENDING_INDEX -> ACTIVE` unless
the caller supplies a verified source-manifest reference. Approval rules accept trusted actor IDs,
not request-body identities.

- [ ] **Step 6: Add the explicit permission mappings**

Knowledge Manager receives policy content management and Collection activation proposal/approval
only when separately resource-scoped. Compliance Reviewer receives snapshot/policy review. System
Administrator receives allowlist metadata management and technical health reads, but not policy or
Case body reads. `search_collection.execute_activation` is Service Account-only and still requires
an approved activation record.

- [ ] **Step 7: Run tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/policy/test_policy_contracts.py apps/api/tests/retrieval/test_retrieval_contracts.py apps/api/tests/security/test_policy_retrieval_permissions.py -q
python -m ruff check packages/schemas apps/api/app/domain/policy apps/api/app/security apps/api/tests/policy apps/api/tests/retrieval apps/api/tests/security/test_policy_retrieval_permissions.py
python -m mypy packages/schemas apps/api/app/domain/policy apps/api/app/security
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/schemas aus-finops-ai-copilot/apps/api/app/domain/policy aus-finops-ai-copilot/apps/api/app/security aus-finops-ai-copilot/apps/api/tests/policy aus-finops-ai-copilot/apps/api/tests/retrieval aus-finops-ai-copilot/apps/api/tests/security/test_policy_retrieval_permissions.py
git commit -m "feat: define policy and retrieval contracts"
```

### Task 2: Add policy, official source, Bundle, and Collection governance tables

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0005_policy_hybrid_retrieval.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_policy_retrieval_migration.py`
- Create: `aus-finops-ai-copilot/docs/migrations/0005-policy-hybrid-retrieval.md`

**Interfaces:**
- Consumes: Plan 03 revision `0004`, Plan 01 approval/audit/config tables, and Task 1 enum values.
- Produces: PostgreSQL constraints and indexes required by Tasks 3–21.

Create these tables:

- `tenant_policies`: tenant-scoped policy identity, title, product area, jurisdiction, lifecycle,
  nullable current/pending version IDs, creator, version, timestamps.
- `tenant_policy_versions`: immutable policy/source-version link, version number, applicability
  dates, approval status, activation status, approval reference, manifest/config references,
  superseded version, content hash, timestamps.
- `official_source_allowlists`: stable metadata-only source identity, authority/jurisdiction,
  lifecycle status, nullable current/pending allowlist-version IDs, nullable current/pending
  snapshot IDs, CAS version, and timestamps. It stores no fetched body or mutable network policy.
- `official_source_allowlist_versions`: immutable normalized HTTPS origin, allowed path prefixes,
  exact first-fetch entrypoint URL, redirect policy, expected content types, sync-schedule reference,
  proposal/approval references,
  previous-version link, configuration hash, version number, and timestamps. Add/change/re-enable
  creates a new pending version; two-person approval atomically advances the source identity's
  current version and supersedes the prior version without overwriting it.
- `official_source_sync_jobs` and `official_source_sync_attempts`: durable schedule/work state,
  cancel flag, lease/heartbeat/attempts/finite errors, and append-only attempt metadata.
- `official_sync_receipts`: immutable source/config version, request time, final canonical URL,
  response metadata, content hash, result kind, and safety-manifest reference; no response body.
- `official_snapshots`: immutable official source/version, authority, jurisdiction, snapshot
  version, effective dates, object/source-version refs, diff ref, approval and activation status,
  current/pending relationships, content hash, timestamps.
- `official_snapshot_diffs`: immutable old/new snapshot IDs, structural change summary, hash, safety
  findings, and review classification; no executable HTML/script.
- `retrieval_bundles`: trusted scope IDs, purpose, input HMAC, request signature, fingerprint/config
  versions, logical/physical Collection references, health snapshot, integrity hash, timestamps.
- `retrieval_attempts`: immutable Bundle attempt number/kind/parent, query HMAC, reason code, route
  provenance availability, timing/cost metadata without query text.
- `retrieval_candidates`: immutable candidate identity/rank/score observations/config/source refs.
- `retrieval_candidate_validations`: immutable pass/drop result, reason, authoritative versions.
- `retrieval_selections`: immutable selected Chunk/Parent/neighbor refs, rerank observation,
  coverage role, order, token estimate, and Citation reference.
- `search_collection_versions`: family, physical name, schema/config versions, manifest, build and
  reconciliation status, Gold/security/capacity report refs, health, timestamps.
- `search_alias_activations`: candidate/current physical versions, first/second Knowledge Manager,
  approval records, hard-gate snapshot/hash, execution actor, CAS version, timestamps.
- `search_collection_health_events`: append-only family/physical version, health state, reason,
  observation source, timestamps.

Database enforcement includes tenant-leading composite FKs, append-only triggers, one pending policy
version, one current active policy version, exact
approval/activation field pairing, different-human approval checks, immutable allowlist versions,
allowlist origin/path normalization constraints, one active sync Job per source/config, unique sync
receipt idempotency,
two Retrieval Attempts maximum, no raw-query column, score availability/value checks, unique
candidate per Bundle/Attempt/entity, immutable Bundle integrity fields, unique physical Collection
name, and one unexecuted Alias activation per family/candidate.

Legacy migration:

- classify old `policy`, `product_terms`, and `manual` Documents as
  `legacy_reference/quarantined`;
- create controlled legacy policy/source references only when source metadata is valid;
- create no approval, current version, index Job, Outbox, Bundle, or active Alias record;
- preserve old pgvector Chunks/RetrievalLog as read-only baseline tables;
- record deterministic count/checksum in `migration_runs`.

- [ ] **Step 1: Write migration tests for new constraints**

Test cross-tenant policy version rejection, same user approving their upload, activation without
manifest, same System Administrator completing both allowlist steps, mutation of an approved
allowlist version, allowlist current-version switch without an approved pending version, raw-query
column absence, third retrieval Attempt rejection, score-value mismatch, mutable Bundle rejection,
and Alias execution without two distinct Knowledge Managers.

- [ ] **Step 2: Write legacy migration tests**

Seed policy/product/manual/historical/template Documents. Assert only the three policy-class types
become policy legacy references; none receives approval/current/active/index status; historical
remains governed by Plan 07 quarantine and templates remain outside policy retrieval.

- [ ] **Step 3: Run migration tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/integration/test_policy_retrieval_migration.py -q
```

Expected: FAIL because revision `0005` and the tables do not exist.

- [ ] **Step 4: Implement the additive migration**

Create tables before references, backfill legacy rows in deterministic primary-key batches, write
`migration_runs` count/checksum, validate constraints, then add read-path indexes. Do not enqueue
tasks or access Milvus from Alembic.

- [ ] **Step 5: Document forward and disposable rollback behavior**

Permit downgrade only when no Plan 04 policy/snapshot/Bundle/Collection-governance row exists.
Non-empty development databases use forward repair. Downgrade never deletes Plan 01–03 audit or
source records and never changes a Milvus Alias.

- [ ] **Step 6: Exercise upgrade, retry, and empty-data downgrade**

Run:

```powershell
python -m pytest apps/api/tests/integration/test_policy_retrieval_migration.py -q
python -m alembic -c apps/api/alembic.ini upgrade 0005
python -m alembic -c apps/api/alembic.ini upgrade 0005
python -m alembic -c apps/api/alembic.ini downgrade 0004
python -m alembic -c apps/api/alembic.ini upgrade 0005
```

Expected: tests pass; retry is idempotent; disposable downgrade/upgrade follows the documented
empty-new-data precondition.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/alembic/versions/0005_policy_hybrid_retrieval.py aus-finops-ai-copilot/apps/api/tests/integration/test_policy_retrieval_migration.py aus-finops-ai-copilot/docs/migrations/0005-policy-hybrid-retrieval.md
git commit -m "feat: add policy and retrieval governance schema"
```

### Task 3: Map scoped models and repositories

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/models/policy.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/official_source.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/retrieval_bundle.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/search_collection.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/document.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/retrieval.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/policy_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/official_source_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/retrieval_bundle_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/search_collection_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/policy/test_policy_repositories.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/official_sources/test_official_source_repositories.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/retrieval/test_bundle_repositories.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/retrieval/test_collection_repositories.py`

**Interfaces:**

```python
class PolicyRepository:
    async def get_current_for_update(
        self, *, tenant_id: UUID, policy_id: UUID
    ) -> TenantPolicy | None: ...

    async def list_applicable_current_versions(
        self,
        *,
        tenant_id: UUID,
        product_area: str,
        jurisdiction: str,
        applicability_date: date,
    ) -> Sequence[TenantPolicyVersion]: ...


class OfficialSourceRepository:
    async def claim_sync_job(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedOfficialSyncJob | SyncClaimRejected: ...

    async def list_approved_applicable_snapshots(
        self,
        *,
        jurisdiction: str,
        applicability_date: date,
    ) -> Sequence[OfficialSnapshot]: ...


class RetrievalBundleRepository:
    async def create_bundle_with_attempt(
        self,
        *,
        scope: TrustedRetrievalScope,
        purpose: RetrievalPurpose,
        fingerprints: FingerprintSet,
        attempt: RetrievalAttemptRef,
        configuration: RetrievalExecutionConfigRef,
    ) -> RetrievalBundle: ...

    async def append_candidates_and_validations(
        self,
        *,
        bundle_id: UUID,
        attempt_id: UUID,
        candidates: Sequence[HybridCandidateRef],
        validations: Sequence[CandidateValidationRecord],
    ) -> None: ...

    async def load_hydration_projection(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        run_id: UUID,
        bundle_id: UUID,
    ) -> BundleHydrationProjection | None: ...


class SearchCollectionRepository:
    async def lock_family(
        self, *, family: SearchCollectionFamily
    ) -> SearchCollectionFamilyState: ...

    async def record_activation_approval(
        self,
        *,
        activation_id: UUID,
        approver: AuthorizedActor,
        expected_version: int,
    ) -> AliasActivation | None: ...
```

Every content-bearing policy/retrieval method requires trusted tenant/Case scope. Platform allowlist
and Collection metadata methods return metadata-only projections. Watchdog scans return opaque IDs
and tenant/source IDs without bodies.

- [ ] **Step 1: Write repository scope and race tests**

Test tenant isolation, applicability dates, current/pending separation, two concurrent policy
activations, two sync Workers claiming one job, stale leases, immutable attempts, two concurrent
Alias approvals, stale activation execution, metadata-only System Administrator projections, and
Bundle hydration scope.

- [ ] **Step 2: Run repository tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/policy/test_policy_repositories.py apps/api/tests/official_sources/test_official_source_repositories.py apps/api/tests/retrieval/test_bundle_repositories.py apps/api/tests/retrieval/test_collection_repositories.py -q
```

Expected: FAIL because the models and repositories do not exist.

- [ ] **Step 3: Implement explicit ORM mappings**

Map all migration columns with security-sensitive relationships set to `lazy="raise"`. Keep legacy
`Document`, `Chunk`, and `RetrievalLog` mappings read-only through named legacy adapters; do not
reuse them for active Milvus retrieval.

- [ ] **Step 4: Implement conditional claims and CAS updates**

Sync Job claim, policy current-version switch, Bundle finalization, Alias approval, and Alias
execution use conditional `UPDATE ... RETURNING`. A zero-row result is a typed conflict; no stale
owner or stale approver silently overwrites newer state.

- [ ] **Step 5: Run tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/policy/test_policy_repositories.py apps/api/tests/official_sources/test_official_source_repositories.py apps/api/tests/retrieval/test_bundle_repositories.py apps/api/tests/retrieval/test_collection_repositories.py -q
python -m ruff check apps/api/app/models apps/api/app/repositories apps/api/tests/policy apps/api/tests/official_sources apps/api/tests/retrieval
python -m mypy apps/api/app/models apps/api/app/repositories
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/models aus-finops-ai-copilot/apps/api/app/repositories aus-finops-ai-copilot/apps/api/tests/policy aus-finops-ai-copilot/apps/api/tests/official_sources aus-finops-ai-copilot/apps/api/tests/retrieval
git commit -m "feat: persist policy retrieval and collection state"
```

### Task 4: Route tenant policy uploads and legacy reprocessing through Plan 03 safety

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/tenant_policy_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/policies.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/document_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/documents.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/policy/test_tenant_policy_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_policy_upload_routes.py`

**Interfaces:**

```python
class TenantPolicyUploadRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    client_request_id: UUID
    title: str
    applicability: PolicyApplicability
    original_filename: str
    declared_content_type: str
    declared_size_bytes: int = Field(ge=1)


class TenantPolicyService:
    async def upload(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        request: TenantPolicyUploadRequest,
        stream: AsyncIterator[bytes],
    ) -> PolicyVersionRef: ...

    async def request_legacy_reprocessing(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        legacy_document_id: UUID,
        client_request_id: UUID,
    ) -> PolicyVersionRef: ...
```

Upload delegates byte admission, opaque storage, file safety, canonical pages, Parent/Child creation,
and durable processing to Plan 03. It does not create search jobs until review approval in Task 5.

- [ ] **Step 1: Write upload and legacy-reprocess tests**

Cover Knowledge Manager authorization, cross-tenant denial, streaming limits, opaque keys, duplicate
client request, generic `historical_case` denial, old policy explicit reprocess, repeated reprocess,
and absence of approval/index jobs before successful safe processing.

- [ ] **Step 2: Run tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/policy/test_tenant_policy_service.py apps/api/tests/api/test_policy_upload_routes.py -q
```

Expected: FAIL because the service and schemas do not exist.

- [ ] **Step 3: Implement policy upload over Plan 03 services**

Create a tenant-policy identity and pending immutable source version in the same transaction as the
Plan 03 processing Job, Outbox, and audit event. Derive tenant/uploader from trusted actor. Store
title/applicability metadata under strict schemas; document text remains in controlled storage and
authoritative source tables.

- [ ] **Step 4: Replace legacy active upload behavior**

The legacy generic upload route rejects active policy-class creation with a migration response that
points to the typed policy endpoint. Legacy reprocessing loads only the controlled object reference,
creates a new source version, and starts at malware scanning. It never copies old approval or Chunk
state.

- [ ] **Step 5: Run tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/policy/test_tenant_policy_service.py apps/api/tests/api/test_policy_upload_routes.py -q
python -m ruff check apps/api/app/services/tenant_policy_service.py apps/api/app/schemas/policies.py apps/api/app/routers/documents.py apps/api/tests/policy apps/api/tests/api/test_policy_upload_routes.py
python -m mypy apps/api/app/services/tenant_policy_service.py apps/api/app/schemas/policies.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/tenant_policy_service.py aus-finops-ai-copilot/apps/api/app/schemas/policies.py aus-finops-ai-copilot/apps/api/app/services/document_service.py aus-finops-ai-copilot/apps/api/app/routers/documents.py aus-finops-ai-copilot/apps/api/tests/policy aus-finops-ai-copilot/apps/api/tests/api/test_policy_upload_routes.py
git commit -m "feat: add safe tenant policy intake"
```

### Task 5: Implement tenant policy review, approved-pending-index, and atomic activation

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/policy_review_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/policy_activation_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/source_index_planning_service.py`
- Modify: `aus-finops-ai-copilot/apps/milvus_worker/source_reconciler.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/policy/test_policy_review_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/policy/test_policy_activation_service.py`

**Interfaces:**

```python
class PolicyReviewService:
    async def decide(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        policy_id: UUID,
        source_version_id: UUID,
        decision: Literal["approve", "reject"],
        reason: str,
        expected_version: int,
    ) -> PolicyVersionRef: ...


class PolicyActivationService:
    async def activate_verified_version(
        self,
        *,
        tenant_id: UUID,
        policy_id: UUID,
        source_version_id: UUID,
        reconciliation_id: UUID,
        expected_policy_version: int,
    ) -> PolicyVersionRef: ...
```

- [ ] **Step 1: Write review independence and state tests**

Test uploader/self-review denial even for a multi-role user, different Compliance Reviewer success,
unsafe/not-ready source denial, rejection audit, duplicate decision, approval preserving
`activation_status=pending_index`, and no active candidate before reconciliation.

- [ ] **Step 2: Write activation ordering and crash tests**

Test staged index completion, searchable Strong verification, old current serving before switch,
CAS current switch, superseding old version, crash after Milvus visibility but before PostgreSQL
switch, replay, stale reconciliation, activation failure, suspension, withdrawal, and old-version
cleanup Jobs.

- [ ] **Step 3: Run tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/policy/test_policy_review_service.py apps/api/tests/policy/test_policy_activation_service.py -q
```

Expected: FAIL because review and activation services do not exist.

- [ ] **Step 4: Implement review with immutable approval**

Validate exact safely processed source version and applicability metadata, require a different human
Compliance Reviewer, append approval plus audit, transition to `PENDING_INDEX`, and atomically create
tenant-policy `UPSERT_CHUNK`/`RECONCILE_SOURCE` Jobs and Outbox rows using Plan 03 deterministic
identities. Rejection creates no index work.

- [ ] **Step 5: Implement verified activation**

Consume only a completed reconciliation for the same source/config/physical Collection. Confirm
searchable Strong proof, then transactionally switch policy current version, mark new activation
active, supersede old authority state, and create old-version retire/delete Jobs plus Outbox. If
the transaction fails, PostgreSQL continues accepting only the old current version.

- [ ] **Step 6: Run tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/policy/test_policy_review_service.py apps/api/tests/policy/test_policy_activation_service.py -q
python -m ruff check apps/api/app/services/policy_review_service.py apps/api/app/services/policy_activation_service.py apps/api/tests/policy apps/milvus_worker/source_reconciler.py
python -m mypy apps/api/app/services/policy_review_service.py apps/api/app/services/policy_activation_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/policy_review_service.py aus-finops-ai-copilot/apps/api/app/services/policy_activation_service.py aus-finops-ai-copilot/apps/api/app/services/source_index_planning_service.py aus-finops-ai-copilot/apps/milvus_worker/source_reconciler.py aus-finops-ai-copilot/apps/api/tests/policy
git commit -m "feat: approve and activate tenant policy versions"
```

### Task 6: Implement four-eyes official source allowlist administration

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/official_source_admin_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/official_sources.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/official_sources.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/official_sources/test_official_source_admin_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_official_source_admin_routes.py`

**Interfaces:**

```python
class OfficialSourceProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    client_request_id: UUID
    authority: str
    jurisdiction: str
    https_origin: str
    path_prefixes: tuple[str, ...]
    expected_content_types: tuple[str, ...]
    sync_schedule_ref: str


class OfficialSourceMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source_id: UUID
    authority: str
    jurisdiction: str
    https_origin: str
    path_prefixes: tuple[str, ...]
    status: OfficialSourceStatus
    current_config_version_id: UUID | None
    pending_config_version_id: UUID | None
    current_configuration_hash: str | None
    pending_configuration_hash: str | None
    version: int = Field(ge=1)


class OfficialSourceAdminService:
    async def propose(
        self,
        *,
        actor: AuthorizedActor,
        request: OfficialSourceProposal,
    ) -> OfficialSourceMetadata: ...

    async def approve(
        self,
        *,
        actor: AuthorizedActor,
        source_id: UUID,
        expected_version: int,
        reason: str,
    ) -> OfficialSourceMetadata: ...

    async def suspend(
        self,
        *,
        actor: AuthorizedActor,
        source_id: UUID,
        expected_version: int,
        reason: str,
    ) -> OfficialSourceMetadata: ...
```

Only normalized HTTPS origins and path prefixes are accepted. Credentials, arbitrary headers,
policy body, and Case data are not exposed through this API.

- [ ] **Step 1: Write proposal/approval/suspension tests**

Cover HTTP rejection, URL userinfo, fragments, wildcard hosts, IP literals, localhost/private/
link-local/reserved addresses, ambiguous IDN, encoded traversal, paths outside prefix, redirects
outside origin, same-admin approval denial, two-admin add/change approval, preservation of the
previous immutable configuration, single-admin suspension, and two-admin re-enable.

- [ ] **Step 2: Write metadata-only response tests**

Assert System Administrator responses contain origin/path/status/config/version/approval metadata
only and cannot retrieve fetched snapshot bodies, tenant policies, or Case content.

- [ ] **Step 3: Run tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/official_sources/test_official_source_admin_service.py apps/api/tests/api/test_official_source_admin_routes.py -q
```

Expected: FAIL because the service/routes do not exist.

- [ ] **Step 4: Implement normalized proposals and Plan 01 four-eyes approval**

Canonicalize hostname with IDNA, scheme, port, and path prefix before signing the proposal. Add/
change/re-enable creates an approval object requiring a second different human System Administrator.
Suspension commits immediately with Audit and cancels future sync dispatch.

- [ ] **Step 5: Implement thin metadata-only routes**

Expose propose/list/get/approve/suspend/re-enable endpoints under `/admin/official-sources`. Resolve
actors server-side, use version CAS, return generic 404 for unauthorized scope, and never accept
fetch URLs outside the approved proposal object.

- [ ] **Step 6: Run tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/official_sources/test_official_source_admin_service.py apps/api/tests/api/test_official_source_admin_routes.py -q
python -m ruff check apps/api/app/services/official_source_admin_service.py apps/api/app/schemas/official_sources.py apps/api/app/routers/official_sources.py apps/api/tests/official_sources apps/api/tests/api/test_official_source_admin_routes.py
python -m mypy apps/api/app/services/official_source_admin_service.py apps/api/app/schemas/official_sources.py apps/api/app/routers/official_sources.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/official_source_admin_service.py aus-finops-ai-copilot/apps/api/app/schemas/official_sources.py aus-finops-ai-copilot/apps/api/app/routers/official_sources.py aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/tests/official_sources aus-finops-ai-copilot/apps/api/tests/api/test_official_source_admin_routes.py
git commit -m "feat: govern official source allowlists"
```

### Task 7: Build the SSRF-safe official `PolicySourceProvider`

**Files:**
- Create: `aus-finops-ai-copilot/packages/policy_sources/__init__.py`
- Create: `aus-finops-ai-copilot/packages/policy_sources/contracts.py`
- Create: `aus-finops-ai-copilot/packages/policy_sources/ssrf_policy.py`
- Create: `aus-finops-ai-copilot/packages/policy_sources/http_provider.py`
- Create: `aus-finops-ai-copilot/tests/policy_sources/test_ssrf_policy.py`
- Create: `aus-finops-ai-copilot/tests/policy_sources/test_http_provider.py`

**Interfaces:**

```python
class PolicySourceProvider(Protocol):
    async def fetch(
        self,
        *,
        approved_source: ApprovedOfficialSource,
        conditional: ConditionalFetchHeaders,
        limits: OfficialFetchLimits,
    ) -> OfficialFetchResult: ...


class OfficialFetchResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    final_url: str
    status_code: int
    content_type: str
    body_stream_ref: UUID | None
    not_modified: bool
    content_length: int | None
    etag_fingerprint: str | None
    last_modified: datetime | None
```

No runtime method accepts a bare URL. `body_stream_ref` points to bounded quarantine storage and is
consumable only by the Plan 03 safety pipeline.

- [ ] **Step 1: Write DNS, redirect, and streaming-limit tests**

Use a deterministic local test resolver/server. Cover public allowlisted resolution, DNS rebinding,
mixed public/private answers, IPv4/IPv6 private/link-local/loopback/reserved ranges, redirect loops,
redirect to another host/path, HTTPS downgrade, chunked body beyond limit, content-length beyond
limit, unsupported content type, slow headers/body, and conditional 304.

- [ ] **Step 2: Run tests and confirm failure**

Run:

```powershell
python -m pytest tests/policy_sources/test_ssrf_policy.py tests/policy_sources/test_http_provider.py -q
```

Expected: FAIL because the provider package does not exist.

- [ ] **Step 3: Implement immutable fetch policy evaluation**

Resolve and validate the configured exact entrypoint immediately before connect, pin the validated address
for that request, validate TLS hostname, apply approved origin/path and content-type rules, and
re-evaluate every redirect. Reject proxies inherited from environment unless explicitly approved
deployment configuration enables one.

- [ ] **Step 4: Implement bounded streaming to quarantine storage**

Stream fixed-size blocks, calculate content hash, enforce declared and observed size/time limits,
discard partial objects on failure, and return only an opaque stream reference. Do not parse HTML,
PDF, or office data in the network client.

- [ ] **Step 5: Run tests and static checks**

Run:

```powershell
python -m pytest tests/policy_sources/test_ssrf_policy.py tests/policy_sources/test_http_provider.py -q
python -m ruff check packages/policy_sources tests/policy_sources
python -m mypy packages/policy_sources
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/packages/policy_sources aus-finops-ai-copilot/tests/policy_sources
git commit -m "feat: add safe official policy source provider"
```

### Task 8: Add durable official sync, immutable receipts, diffs, and manual review

**Files:**
- Create: `aus-finops-ai-copilot/apps/worker/worker/policy/__init__.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/policy/tasks.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/policy/sync_runner.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/policy/watchdog.py`
- Create: `aus-finops-ai-copilot/packages/policy_sources/snapshot_diff.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/official_snapshot_service.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/dispatchers/outbox_dispatcher.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/policy/test_sync_runner.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/policy/test_sync_watchdog.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/official_sources/test_official_snapshot_service.py`

**Interfaces:**

```python
class SnapshotDiff(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    previous_snapshot_id: UUID | None
    candidate_snapshot_id: UUID
    added_section_hashes: tuple[str, ...]
    removed_section_hashes: tuple[str, ...]
    changed_section_hashes: tuple[str, ...]
    effective_date_changed: bool
    safety_finding_codes: tuple[str, ...]
    integrity_hash: str


class OfficialSnapshotApprovalPolicy(Protocol):
    def classify(
        self, *, diff: SnapshotDiff, config_version: str
    ) -> OfficialSnapshotDecision: ...


class V1ManualSnapshotApprovalPolicy:
    def classify(
        self, *, diff: SnapshotDiff, config_version: str
    ) -> OfficialSnapshotDecision:
        return OfficialSnapshotDecision.MANUAL_REVIEW_REQUIRED


class OfficialSnapshotService:
    async def decide_changed_snapshot(
        self,
        *,
        actor: AuthorizedActor,
        snapshot_id: UUID,
        decision: Literal["approve", "reject"],
        reason: str,
        expected_version: int,
    ) -> OfficialSnapshotRef: ...

    async def activate_verified_snapshot(
        self,
        *,
        service_actor: AuthorizedActor,
        snapshot_id: UUID,
        reconciliation_id: UUID,
        expected_source_state_version: int,
    ) -> OfficialSnapshotRef: ...
```

- [ ] **Step 1: Write durable sync lifecycle tests**

Cover Outbox payload containing only `sync_job_id`, duplicate delivery, conditional claim, lease,
heartbeat, cancellation, suspended source, Worker crash before/after fetch/storage/receipt,
Watchdog requeue, finite retries, and stale-owner finalization denial.

- [ ] **Step 2: Write same-hash/diff/review tests**

Test 304 and same content hash receipt-only paths, changed content creating immutable snapshot/diff,
Plan 03 file-safety failure, auto policy always manual, Compliance Reviewer approval, rejection,
duplicate review, and no index Job before approval. Also test old-current snapshot service during
indexing, searchable Strong verification, source-level reconciliation, atomic current/pending
switch, stale reconciliation, replay after crash, and old-snapshot retirement.

- [ ] **Step 3: Run tests and confirm failure**

Run:

```powershell
python -m pytest apps/worker/tests/policy/test_sync_runner.py apps/worker/tests/policy/test_sync_watchdog.py apps/api/tests/official_sources/test_official_snapshot_service.py -q
```

Expected: FAIL because the sync runner and snapshot service do not exist.

- [ ] **Step 4: Implement leased background sync**

Dispatcher sends only the Job ID. Runner claims PostgreSQL work, reloads approved metadata, fetches
through `PolicySourceProvider`, writes an immutable receipt, and passes changed content to Plan 03
scan/sanitize/OCR/parse/Parent-Child processing. Heartbeats and CAS protect every completion.

- [ ] **Step 5: Implement safe structural diff and manual decision**

Compare sanitized canonical page/block structures, hashes, effective-date metadata, added/removed
sections, and safety findings. Store no executable source markup. V1 policy always requires a human
Compliance Reviewer for changed bodies. Approval appends audit, sets approval approved/activation
pending index, and atomically creates official-policy index Jobs/Outbox.

- [ ] **Step 6: Implement verified official snapshot activation**

Accept only a completed reconciliation and searchable Strong proof bound to the same snapshot,
source version, configuration, and physical Collection. In one PostgreSQL transaction, advance the
allowlist source's current snapshot pointer, clear its pending pointer, activate the new snapshot,
supersede the old snapshot, and enqueue deterministic old-version retirement Jobs/Outbox. A crash
before the transaction leaves the old snapshot authoritative; replay uses CAS and idempotent Jobs.

- [ ] **Step 7: Run tests and static checks**

Run:

```powershell
python -m pytest apps/worker/tests/policy/test_sync_runner.py apps/worker/tests/policy/test_sync_watchdog.py apps/api/tests/official_sources/test_official_snapshot_service.py -q
python -m ruff check apps/worker/worker/policy packages/policy_sources/snapshot_diff.py apps/api/app/services/official_snapshot_service.py apps/worker/tests/policy apps/api/tests/official_sources
python -m mypy apps/worker/worker/policy packages/policy_sources/snapshot_diff.py apps/api/app/services/official_snapshot_service.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/worker/worker/policy aus-finops-ai-copilot/packages/policy_sources/snapshot_diff.py aus-finops-ai-copilot/apps/api/app/services/official_snapshot_service.py aus-finops-ai-copilot/apps/worker/worker/dispatchers/outbox_dispatcher.py aus-finops-ai-copilot/apps/worker/tests/policy aus-finops-ai-copilot/apps/api/tests/official_sources
git commit -m "feat: sync and review official policy snapshots"
```

### Task 9: Define and populate all three authoritative Collection schemas

**Files:**
- Modify: `aus-finops-ai-copilot/packages/retrieval/milvus/schemas.py`
- Modify: `aus-finops-ai-copilot/packages/retrieval/milvus/collection_manager.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/policy_projection_builder.py`
- Create: `aus-finops-ai-copilot/tests/retrieval/milvus/test_policy_schemas.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/tests/test_policy_projection_builder.py`

**Interfaces:**
- Consumes: Plan 03 common fields/explicit schema manager and approved source/index Jobs.
- Produces: candidate physical schemas for `case_attachment_chunks`, `tenant_policy_chunks`, and
  `official_policy_chunks`, plus source-family projection builders.

Tenant-policy fields add `tenant_id` Partition Key, `policy_id`, product area, jurisdiction,
approval/activation status, and effective dates. Official-policy fields add official policy ID,
authority, jurisdiction, snapshot version, approval/activation status, and effective dates. Dynamic
fields remain disabled. All VARCHAR lengths, vector dimension, analyzer/BM25, HNSW, and index
parameters are mandatory evaluated inputs.

- [ ] **Step 1: Write schema and projection tests**

Assert exact fields/nullability/types, Partition Key rules, no `case_id` in policy entities,
required authority/jurisdiction in official entities, no PII/body fields beyond `search_text`, no
dynamic fields, deterministic IDs, staged visibility, and rejection without explicit config.

- [ ] **Step 2: Run tests and confirm failure**

Run:

```powershell
python -m pytest tests/retrieval/milvus/test_policy_schemas.py apps/milvus_worker/tests/test_policy_projection_builder.py -q
```

Expected: FAIL because policy schemas/projections do not exist.

- [ ] **Step 3: Implement schema templates and projection builders**

Build scalars only from authoritative PostgreSQL source/version/policy records. Milvus lifecycle
fields are projections, never authority. Use source-family-specific allowlists so an attachment Job
cannot populate a policy field and an official Job cannot include tenant scope.

- [ ] **Step 4: Verify candidate Collections in development Milvus**

Run:

```powershell
docker compose --profile milvus up -d
python -m pytest tests/retrieval/milvus/test_policy_schemas.py apps/milvus_worker/tests/test_policy_projection_builder.py -q -m "unit or milvus_integration"
python -m ruff check packages/retrieval/milvus apps/milvus_worker/policy_projection_builder.py tests/retrieval/milvus apps/milvus_worker/tests
python -m mypy packages/retrieval/milvus apps/milvus_worker/policy_projection_builder.py
```

Expected: all commands exit 0; only explicitly named candidate/test Collections are created and no
stable Alias changes.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/packages/retrieval/milvus aus-finops-ai-copilot/apps/milvus_worker/policy_projection_builder.py aus-finops-ai-copilot/tests/retrieval/milvus aus-finops-ai-copilot/apps/milvus_worker/tests
git commit -m "feat: add authoritative policy collection schemas"
```

### Task 10: Implement the Strong Milvus native hybrid read provider

**Files:**
- Create: `aus-finops-ai-copilot/packages/retrieval/contracts.py`
- Create: `aus-finops-ai-copilot/packages/retrieval/filters.py`
- Create: `aus-finops-ai-copilot/packages/retrieval/milvus/hybrid_reader.py`
- Create: `aus-finops-ai-copilot/tests/retrieval/test_filter_builder.py`
- Create: `aus-finops-ai-copilot/tests/retrieval/milvus/test_hybrid_reader.py`
- Create: `aus-finops-ai-copilot/tests/security/test_milvus_reader_permissions.py`

**Interfaces:**

```python
class HybridRetrievalProvider(Protocol):
    async def hybrid_search(
        self,
        *,
        query_text: str,
        domain: RetrievalDomain,
        trusted_filter: TrustedMilvusFilter,
        config: RetrievalExecutionConfig,
    ) -> Sequence[HybridCandidateRef]: ...
```

`TrustedMilvusFilter` is a sealed server-created DTO; it is not a string accepted from Agent/API.

- [ ] **Step 1: Write deterministic filter tests**

Assert Case filters force tenant + Case + searchable; tenant policy forces tenant + approved +
active + applicability date; official policy forces an activated Official Authority Scope's explicit
source IDs, each source's current approved + active snapshot, jurisdiction and effective date;
query text cannot inject filter expressions; experience domain is rejected in Plan 04.

- [ ] **Step 2: Write hybrid request and score-provenance tests**

Using the locked PyMilvus feature probe, assert one native hybrid request contains Dense and built-in
BM25 Sparse routes, `RRFRanker(k=explicit_config)`, Strong consistency, explicit route limits, and
bounded output. Assert unavailable route scores become `NOT_EXPOSED`, not zero.

- [ ] **Step 3: Write credential-denial tests**

Assert Retrieval Service can Search/Query only managed Collections; cannot Insert/Upsert/Delete/
Alter/Alias; Milvus Worker still cannot Search; frontend/API identities have no Milvus credentials.

- [ ] **Step 4: Run tests and confirm failure**

Run:

```powershell
python -m pytest tests/retrieval/test_filter_builder.py tests/retrieval/milvus/test_hybrid_reader.py tests/security/test_milvus_reader_permissions.py -q
```

Expected: FAIL because the provider/filter builder do not exist.

- [ ] **Step 5: Implement sealed filters and native hybrid search**

Map each domain to one stable Alias and exact scalar expression from trusted DTO values. Call
Milvus hybrid search once with explicit Dense/BM25 requests, native RRF, Strong consistency, and
candidate limit. Return IDs/scores/minimal scalars only; never expose `search_text`.

- [ ] **Step 6: Run tests and static checks**

Run:

```powershell
python -m pytest tests/retrieval/test_filter_builder.py tests/retrieval/milvus/test_hybrid_reader.py tests/security/test_milvus_reader_permissions.py -q
python -m ruff check packages/retrieval tests/retrieval tests/security/test_milvus_reader_permissions.py
python -m mypy packages/retrieval
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/packages/retrieval aus-finops-ai-copilot/tests/retrieval aus-finops-ai-copilot/tests/security/test_milvus_reader_permissions.py
git commit -m "feat: add strong milvus hybrid reader"
```

### Task 11: Validate every Milvus candidate against PostgreSQL truth

**Files:**
- Create: `aus-finops-ai-copilot/packages/retrieval/validation.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/retrieval_candidate_validation_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/retrieval/test_candidate_validation_service.py`
- Create: `aus-finops-ai-copilot/tests/security/test_candidate_validation_boundaries.py`

**Interfaces:**

```python
class RetrievalCandidateValidationService:
    async def validate(
        self,
        *,
        scope: TrustedRetrievalScope,
        request: DomainRetrievalRequest,
        candidates: Sequence[HybridCandidateRef],
    ) -> CandidateValidationBatch: ...
```

The batch preserves input rank order, returns valid references and a per-reason drop count, and
contains no canonical text.

- [ ] **Step 1: Write domain validation matrix tests**

Cover wrong tenant, wrong Case, not-ready attachment, noncurrent/superseded source, suspended/
withdrawn policy, unapproved snapshot, date boundaries, null effective end, wrong jurisdiction,
wrong hash/config/physical Collection, retired visibility, deleted authority row, duplicate IDs,
and all-valid order preservation.

- [ ] **Step 2: Run tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/retrieval/test_candidate_validation_service.py tests/security/test_candidate_validation_boundaries.py -q
```

Expected: FAIL because validation service does not exist.

- [ ] **Step 3: Implement one bounded PostgreSQL batch validation**

Fetch by candidate Chunk IDs using tenant-leading queries, join source/current policy/snapshot/
attachment state, compare every expected scalar/hash/config/date, classify each rejection with
`CandidateDropReason`, and emit counts without content. Never trust Milvus metadata when PostgreSQL
is absent or ambiguous.

- [ ] **Step 4: Run tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/retrieval/test_candidate_validation_service.py tests/security/test_candidate_validation_boundaries.py -q
python -m ruff check packages/retrieval/validation.py apps/api/app/services/retrieval_candidate_validation_service.py apps/api/tests/retrieval tests/security/test_candidate_validation_boundaries.py
python -m mypy packages/retrieval/validation.py apps/api/app/services/retrieval_candidate_validation_service.py
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/packages/retrieval/validation.py aus-finops-ai-copilot/apps/api/app/services/retrieval_candidate_validation_service.py aus-finops-ai-copilot/apps/api/tests/retrieval aus-finops-ai-copilot/tests/security/test_candidate_validation_boundaries.py
git commit -m "feat: validate retrieval candidates against authority"
```

### Task 12: Expand authoritative Parent/neighbors and apply the external Cross-Encoder

**Files:**
- Create: `aus-finops-ai-copilot/packages/retrieval/expansion.py`
- Create: `aus-finops-ai-copilot/packages/retrieval/reranker.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/retrieval_expansion_service.py`
- Create: `aus-finops-ai-copilot/tests/retrieval/test_parent_neighbor_expansion.py`
- Create: `aus-finops-ai-copilot/tests/retrieval/test_cross_encoder_reranker.py`

**Interfaces:**

```python
class CrossEncoderReranker(Protocol):
    async def score(
        self,
        *,
        query_text: str,
        candidates: Sequence[RerankCandidate],
        config: RerankerConfig,
    ) -> Sequence[RerankScore]: ...


class RetrievalExpansionService:
    async def expand(
        self,
        *,
        scope: TrustedRetrievalScope,
        candidates: Sequence[ValidatedCandidateRef],
        config: ExpansionConfig,
    ) -> Sequence[ExpandedCandidate]: ...
```

- [ ] **Step 1: Write Parent/neighbor scope and budget tests**

Test correct Parent, ordered same-source neighbors, table header inclusion, no cross-source/version/
tenant expansion, deduplication, bounded token estimate, superseded Parent rejection, and document
Prompt Injection remaining labelled untrusted data.

- [ ] **Step 2: Write reranker contract tests**

Test explicit model/config requirement, bounded candidate input, one score per identity, unknown/
duplicate output rejection, timeout/failure typed as required-domain failure, deterministic tie
break by validated fused rank, and no permission/Evidence decisions in reranker output.

- [ ] **Step 3: Run tests and confirm failure**

Run:

```powershell
python -m pytest tests/retrieval/test_parent_neighbor_expansion.py tests/retrieval/test_cross_encoder_reranker.py -q
```

Expected: FAIL because expansion/reranker contracts do not exist.

- [ ] **Step 4: Implement PostgreSQL expansion**

Load canonical Child/Parent/neighbor references under trusted scope after validation. Preserve
locator, extraction quality, source role, and content hashes. Keep canonical text in the bounded
in-memory rerank object only; do not persist it in Bundle.

- [ ] **Step 5: Implement the real-adapter boundary**

Create a configured external Cross-Encoder adapter selected only by versioned evaluated config.
Missing provider credentials/config returns `NOT_CONFIGURED` and blocks required retrieval. Test
adapters remain test-only and cannot be selected by development runtime configuration.

- [ ] **Step 6: Run tests and static checks**

Run:

```powershell
python -m pytest tests/retrieval/test_parent_neighbor_expansion.py tests/retrieval/test_cross_encoder_reranker.py -q
python -m ruff check packages/retrieval/expansion.py packages/retrieval/reranker.py apps/api/app/services/retrieval_expansion_service.py tests/retrieval
python -m mypy packages/retrieval/expansion.py packages/retrieval/reranker.py apps/api/app/services/retrieval_expansion_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/packages/retrieval/expansion.py aus-finops-ai-copilot/packages/retrieval/reranker.py aus-finops-ai-copilot/apps/api/app/services/retrieval_expansion_service.py aus-finops-ai-copilot/tests/retrieval
git commit -m "feat: expand and rerank authoritative chunks"
```

### Task 13: Enforce coverage, diversity, two Attempts, and typed policy gaps

**Files:**
- Create: `aus-finops-ai-copilot/packages/retrieval/coverage.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/domain_retrieval_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/retrieval/test_domain_retrieval_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/retrieval/test_policy_attempt_budget.py`

**Interfaces:**

```python
class DomainRetrievalService:
    async def retrieve_policy_issue(
        self,
        *,
        scope: TrustedRetrievalScope,
        request: PolicyIssueQuery,
        execution_config: RetrievalExecutionConfig,
    ) -> RetrievalExecutionResult: ...

    async def retrieve_case_attachment(
        self,
        *,
        scope: TrustedRetrievalScope,
        request: CaseAttachmentQuery,
        execution_config: RetrievalExecutionConfig,
    ) -> RetrievalExecutionResult: ...
```

- [ ] **Step 1: Write orchestration-order tests**

Assert sealed filter → Milvus → PostgreSQL validation → expansion → rerank → coverage in that order;
Milvus text never reaches later stages; required Collection/reranker/config health failure stops
safely; no pgvector call exists.

- [ ] **Step 2: Write coverage and two-Attempt tests**

Cover duplicate sources, missing official/internal side, definition without exception, source
authority conflicts, correct no-answer, first-round sufficient result, one controlled rewrite with
parent/reason, third Attempt denial, and final typed `policy_gap`.

- [ ] **Step 3: Run tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/retrieval/test_domain_retrieval_service.py apps/api/tests/retrieval/test_policy_attempt_budget.py -q
```

Expected: FAIL because the orchestration service does not exist.

- [ ] **Step 4: Implement deterministic orchestration and coverage result**

Accept domain-specific request types only. Coverage consumes evaluated config for candidate limits
and cutoffs, applies deterministic deduplication/authority/issue coverage rules, and returns missing
coverage codes. It does not generate query text or resolve official/internal conflicts.

- [ ] **Step 5: Enforce the rewrite boundary**

Attempt 2 requires the same Bundle/issue/scope, a parent Attempt 1, and an allowlisted gap reason.
Plan 05 may generate the rewrite text, but this service enforces attempt count and provenance.
After Attempt 2, return `ATTEMPT_BUDGET_EXHAUSTED` plus specific policy gaps.

- [ ] **Step 6: Run tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/retrieval/test_domain_retrieval_service.py apps/api/tests/retrieval/test_policy_attempt_budget.py -q
python -m ruff check packages/retrieval/coverage.py apps/api/app/services/domain_retrieval_service.py apps/api/tests/retrieval
python -m mypy packages/retrieval/coverage.py apps/api/app/services/domain_retrieval_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/packages/retrieval/coverage.py aus-finops-ai-copilot/apps/api/app/services/domain_retrieval_service.py aus-finops-ai-copilot/apps/api/tests/retrieval
git commit -m "feat: enforce bounded domain retrieval coverage"
```

### Task 14: Persist privacy-safe Retrieval Bundles and query Attempt provenance

**Files:**
- Create: `aus-finops-ai-copilot/packages/retrieval/fingerprints.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/retrieval_bundle_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/retrieval/test_retrieval_fingerprints.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/retrieval/test_retrieval_bundle_service.py`
- Create: `aus-finops-ai-copilot/tests/security/test_retrieval_query_privacy.py`

**Interfaces:**

```python
from datetime import date
from typing import Mapping, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretBytes

from packages.schemas.retrieval_types import (
    QueryFingerprint,
    RetrievalDomain,
    RetrievalExecutionConfigRef,
    RetrievalPurpose,
    TrustedFilterSummary,
    TrustedRetrievalScope,
)


class HmacKeyMaterial(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    secret: SecretBytes = Field(exclude=True)
    key_version: str


class TenantHmacKeyProvider(Protocol):
    def get_query_fingerprint_key(
        self, *, tenant_id: UUID, purpose: RetrievalPurpose
    ) -> HmacKeyMaterial: ...


def fingerprint_query(
    *,
    tenant_id: UUID,
    purpose: RetrievalPurpose,
    query_text: str,
    key_provider: TenantHmacKeyProvider,
    canonicalization_version: str,
) -> QueryFingerprint: ...


def build_request_signature(
    *,
    scope: TrustedRetrievalScope,
    purpose: RetrievalPurpose,
    input_fingerprint: QueryFingerprint,
    filter_summary: TrustedFilterSummary,
    applicability_date: date | None,
    configuration: RetrievalExecutionConfigRef,
    physical_collections: Mapping[RetrievalDomain, str],
) -> str: ...
```

- [ ] **Step 1: Write HMAC and canonicalization tests**

Test same tenant/key/version/query stability; different tenant/key/query differences; Unicode and
whitespace canonicalization; amounts/dates/negation/account suffix preservation; key rotation;
absence of raw query from repr/JSON/database/log capture; and separate fingerprints for rewrites.

- [ ] **Step 2: Write Bundle integrity and append tests**

Test input fingerprint, Attempt parentage, request signature input/scope/config/Alias sensitivity,
candidate/validation/selection append order, explicit missing-score states, integrity hash,
duplicate operation idempotency, immutable finalization, and no cross-request semantic cache lookup.

- [ ] **Step 3: Run tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/retrieval/test_retrieval_fingerprints.py apps/api/tests/retrieval/test_retrieval_bundle_service.py tests/security/test_retrieval_query_privacy.py -q
```

Expected: FAIL because fingerprint and Bundle services do not exist.

- [ ] **Step 4: Implement tenant-derived HMAC fingerprints**

Use Plan 01 key material to derive a tenant/purpose key with domain separation. Canonicalize only
Unicode/newlines/redundant whitespace under a versioned function. Store HMAC algorithm/key/
canonicalization versions; never store key or query.

- [ ] **Step 5: Implement append-only Bundle persistence**

Create Bundle/Attempt before provider execution, append candidate validation and selection records,
then finalize one integrity hash over canonical references/config/status. On failure, finalize with
typed error/gap metadata while preserving already committed audit references.

- [ ] **Step 6: Run tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/retrieval/test_retrieval_fingerprints.py apps/api/tests/retrieval/test_retrieval_bundle_service.py tests/security/test_retrieval_query_privacy.py -q
python -m ruff check packages/retrieval/fingerprints.py apps/api/app/services/retrieval_bundle_service.py apps/api/tests/retrieval tests/security/test_retrieval_query_privacy.py
python -m mypy packages/retrieval/fingerprints.py apps/api/app/services/retrieval_bundle_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/packages/retrieval/fingerprints.py aus-finops-ai-copilot/apps/api/app/services/retrieval_bundle_service.py aus-finops-ai-copilot/apps/api/tests/retrieval aus-finops-ai-copilot/tests/security/test_retrieval_query_privacy.py
git commit -m "feat: persist private retrieval bundle provenance"
```

### Task 15: Implement Context Builder hydration with second authority validation

**Files:**
- Create: `aus-finops-ai-copilot/packages/retrieval/context_builder.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/retrieval_context_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/retrieval/test_retrieval_context_service.py`
- Create: `aus-finops-ai-copilot/tests/security/test_context_hydration_revocation.py`

**Interfaces:**

```python
class RetrievalContextService:
    async def hydrate(
        self,
        *,
        actor: AuthorizedActor,
        scope: TrustedRetrievalScope,
        bundle_id: UUID,
        budget: ContextTokenBudget,
    ) -> HydratedRetrievalContext: ...
```

- [ ] **Step 1: Write hydration scope, revocation, and budget tests**

Cover Bundle tenant/Case/Run mismatch, actor permission loss, policy suspension after retrieval,
source supersession, hash change, effective-date invalidation, Alias/config mismatch, missing
selection, exact Parent/neighbor order, token truncation, no partial structure corruption, and
untrusted content labels.

- [ ] **Step 2: Write State/checkpoint minimization tests**

Assert only Bundle ID/selected refs/config/status enter Run State; canonical/search text, raw query,
vectors, and full Bundle candidates are rejected by the Plan 02 typed State schema.

- [ ] **Step 3: Run tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/retrieval/test_retrieval_context_service.py tests/security/test_context_hydration_revocation.py -q
```

Expected: FAIL because Context Builder hydration does not exist.

- [ ] **Step 4: Implement second validation and bounded hydration**

Load Bundle through tenant/Case/Run scope, reauthorize actor, reload every selected authoritative
source/Chunk/current state/date/hash, drop no item silently, and fail with typed stale-Bundle error if
any required selection is invalid. Assemble whole bounded sections by deterministic priority and
record omitted IDs/integrity hash without persisting text.

- [ ] **Step 5: Run tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/retrieval/test_retrieval_context_service.py tests/security/test_context_hydration_revocation.py -q
python -m ruff check packages/retrieval/context_builder.py apps/api/app/services/retrieval_context_service.py apps/api/tests/retrieval tests/security/test_context_hydration_revocation.py
python -m mypy packages/retrieval/context_builder.py apps/api/app/services/retrieval_context_service.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/packages/retrieval/context_builder.py aus-finops-ai-copilot/apps/api/app/services/retrieval_context_service.py aus-finops-ai-copilot/apps/api/tests/retrieval aus-finops-ai-copilot/tests/security/test_context_hydration_revocation.py
git commit -m "feat: hydrate authoritative retrieval context"
```

### Task 16: Build Collection health, rebuild, two-Knowledge-Manager Alias activation, and rollback

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/search_collection_admin_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/search_collections.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/search_collections.py`
- Create: `aus-finops-ai-copilot/scripts/retrieval/build_candidate_collection.py`
- Create: `aus-finops-ai-copilot/scripts/retrieval/request_alias_activation.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/retrieval/test_search_collection_admin_service.py`
- Create: `aus-finops-ai-copilot/tests/retrieval/milvus/test_alias_activation.py`
- Create: `aus-finops-ai-copilot/tests/retrieval/milvus/test_collection_health_gate.py`

**Interfaces:**

```python
class SearchCollectionAdminService:
    async def propose_activation(
        self, *, actor: AuthorizedActor, candidate_version_id: UUID
    ) -> AliasActivation: ...

    async def approve_activation(
        self, *, actor: AuthorizedActor, activation_id: UUID, expected_version: int
    ) -> AliasActivation: ...

    async def execute_approved_activation(
        self, *, service_actor: AuthorizedActor, activation_id: UUID
    ) -> AliasActivationReceipt: ...
```

- [ ] **Step 1: Write hard-gate and approval tests**

Test incomplete manifest, reconciliation mismatch, Gold/security/capacity report failure, unsigned
report, stale config, unhealthy candidate, same Knowledge Manager twice, System Administrator/
Service Account approval denial, valid two-manager approval, stale current Alias, and CAS conflict.

- [ ] **Step 2: Write execution, health, and rollback tests**

Test Collection Admin-only execution, atomic Alias switch, receipt readback, previous physical
version retention, failed switch, Kill Switch, health close/reopen, rebuild from PostgreSQL, and
rollback requiring a new two-manager approval plus all current hard gates.

- [ ] **Step 3: Run tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/retrieval/test_search_collection_admin_service.py tests/retrieval/milvus/test_alias_activation.py tests/retrieval/milvus/test_collection_health_gate.py -q
```

Expected: FAIL because Collection governance does not exist.

- [ ] **Step 4: Implement candidate registration and immutable gate evaluation**

Candidate build command reads authoritative PostgreSQL Chunks, creates `REBUILD_COLLECTION` work,
waits for durable Job completion, reconciles exact manifest, and registers signed report refs. It
cannot change an Alias. Gate evaluation recalculates all report/config hashes at proposal time.

- [ ] **Step 5: Implement approval and technical execution**

Require two distinct human Knowledge Managers with explicit activation scope. After approval,
`svc_milvus_collection_admin` locks family state, verifies expected current Alias and gates again,
switches Alias, reads it back, records the technical receipt, and marks the exact Milvus candidate
configuration `alias_ready` by CAS. This task does not enable ordinary end-user retrieval or retire
the frozen pgvector baseline; Plan 09 owns that final controlled cutover.

- [ ] **Step 6: Run tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/retrieval/test_search_collection_admin_service.py tests/retrieval/milvus/test_alias_activation.py tests/retrieval/milvus/test_collection_health_gate.py -q
python -m ruff check apps/api/app/services/search_collection_admin_service.py apps/api/app/schemas/search_collections.py apps/api/app/routers/search_collections.py scripts/retrieval tests/retrieval/milvus
python -m mypy apps/api/app/services/search_collection_admin_service.py apps/api/app/schemas/search_collections.py scripts/retrieval
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/search_collection_admin_service.py aus-finops-ai-copilot/apps/api/app/schemas/search_collections.py aus-finops-ai-copilot/apps/api/app/routers/search_collections.py aus-finops-ai-copilot/scripts/retrieval aus-finops-ai-copilot/apps/api/tests/retrieval aus-finops-ai-copilot/tests/retrieval/milvus
git commit -m "feat: govern collection alias activation"
```

### Task 17: Create the versioned retrieval Gold Set and metrics

**Files:**
- Create: `aus-finops-ai-copilot/packages/evaluation/retrieval/__init__.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/retrieval/contracts.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/retrieval/dataset.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/retrieval/metrics.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/retrieval/report.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/retrieval/test_dataset.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/retrieval/test_metrics.py`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/retrieval-gold-v1/manifest.json`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/retrieval-gold-v1/queries.jsonl`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/retrieval-gold-v1/README.md`

**Interfaces:**

```python
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.evaluation.protocol.contracts import (
    DatasetSplitRole,
    EvaluationArtifactRef,
    TrialSummary,
)
from packages.schemas.retrieval_types import RetrievalDomain


class RetrievalGoldExample(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    example_id: str
    source_group_id: str
    split_role: DatasetSplitRole
    domain: RetrievalDomain
    synthetic_or_approved_query: str
    expected_chunk_ids: frozenset[UUID]
    acceptable_alternative_chunk_ids: frozenset[UUID]
    expected_source_version_ids: frozenset[UUID]
    required_coverage_labels: frozenset[str]
    expected_no_answer: bool
    hard_security_scenario: str | None


class RetrievalGoldSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    dataset_id: str
    dataset_version: str
    manifest_hash: str
    corpus_manifest_hash: str
    examples: tuple[RetrievalGoldExample, ...]


class EvaluatedRetrievalConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_id: str
    embedding_provider: str
    embedding_model_id: str
    embedding_dimension: int = Field(ge=1)
    reranker_provider: str
    reranker_model_id: str
    child_chunk_size: int = Field(ge=1)
    parent_chunk_size: int = Field(ge=1)
    overlap: int = Field(ge=0)
    dense_limit: int = Field(ge=1)
    bm25_limit: int = Field(ge=1)
    fused_limit: int = Field(ge=1)
    rrf_k: int = Field(ge=1)
    rerank_limit: int = Field(ge=1)
    hnsw_parameters: dict[str, int | float | str]
    bm25_parameters: dict[str, int | float | str]
    reranker_cutoff: float
    neighbor_limit_per_side: int = Field(ge=0)
    context_token_limit: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    timeout_ms: int = Field(ge=1)
    experiment_protocol_ref: EvaluationArtifactRef
    configuration_hash: str


class RetrievalEvaluationReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    provider: Literal["pgvector_baseline", "milvus_candidate"]
    dataset_hash: str
    corpus_manifest_hash: str
    configuration_hash: str
    experiment_protocol_hash: str
    metrics: dict[str, float | int | bool]
    metric_slices: dict[str, dict[str, float | int | bool]]
    trial_summaries: tuple[TrialSummary, ...]
    resource_observations: dict[str, float | int]
    hard_security_passed: bool
    errors: tuple[str, ...]
    report_hash: str
    signature_ref: str
```

Gold examples use synthetic or governance-approved rights-cleared text and include expected relevant
Chunk/source/version/date sets, acceptable alternatives, required authority/coverage labels, and
correct no-answer. Hard security rows include cross-tenant/Case, unapproved/expired/withdrawn/
superseded, Prompt Injection, OCR corruption, wrong hash, and official/internal conflict.
The dataset and every report conform to the Plan 01 `ExperimentProtocol`; Case/source-version groups
cannot cross tuning and locked-holdout splits.

- [ ] **Step 1: Write dataset schema and integrity tests**

Test unique IDs, manifest/file hashes, immutable corpus/config/protocol refs, source-group-safe
tuning/locked-holdout/hard-security splits, complete labels, no raw customer PII, explicit
no-answer, security expectations, and failure when an expected source version is missing. Opening
the locked holdout for tuning invalidates that dataset version.

- [ ] **Step 2: Write metric tests with hand-calculated examples**

Implement and test Recall@K, Precision@K, MRR, nDCG, source/version/date accuracy, coverage,
no-answer accuracy, hard-security pass/fail, latency percentiles, token use, and provider cost.
Hard-security aggregate is conjunction, not an average.

- [ ] **Step 3: Run tests and confirm failure**

Run:

```powershell
python -m pytest tests/evaluation/retrieval/test_dataset.py tests/evaluation/retrieval/test_metrics.py -q
```

Expected: FAIL because the retrieval evaluation package/dataset do not exist.

- [ ] **Step 4: Implement schema, integrity loader, metrics, and signed report format**

Keep existing classification evaluation unchanged. Report every metric by domain and scenario
slice, configuration versions, environment, dataset/protocol hashes, per-trial observations,
approved interval summaries, errors, latency/cost, and hard-gate outcome. Do not invent a passing
threshold in code.

- [ ] **Step 5: Run tests and validate the Gold Set**

Run:

```powershell
python -m pytest tests/evaluation/retrieval/test_dataset.py tests/evaluation/retrieval/test_metrics.py -q
python -m packages.evaluation.retrieval.dataset validate --manifest artifacts/evaluation/retrieval-gold-v1/manifest.json
python -m ruff check packages/evaluation/retrieval tests/evaluation/retrieval
python -m mypy packages/evaluation/retrieval
```

Expected: all commands exit 0 and print one stable dataset hash.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/packages/evaluation/retrieval aus-finops-ai-copilot/tests/evaluation/retrieval aus-finops-ai-copilot/artifacts/evaluation/retrieval-gold-v1
git commit -m "test: add versioned retrieval gold set"
```

### Task 18: Freeze pgvector baseline and run isolated Milvus configuration experiments

**Files:**
- Create: `aus-finops-ai-copilot/packages/evaluation/retrieval/runner.py`
- Create: `aus-finops-ai-copilot/scripts/retrieval/freeze_pgvector_baseline.py`
- Create: `aus-finops-ai-copilot/scripts/retrieval/run_gold_set.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/retrieval/test_runner_isolation.py`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/retrieval-config-candidates.schema.json`
- Create: `aus-finops-ai-copilot/docs/evaluation/plan04-retrieval-experiment.md`

**Interfaces:**

```python
class RetrievalEvaluationRunner:
    async def run(
        self,
        *,
        provider: Literal["pgvector_baseline", "milvus_candidate"],
        dataset: RetrievalGoldSet,
        configuration: EvaluatedRetrievalConfiguration,
    ) -> RetrievalEvaluationReport: ...
```

- [ ] **Step 1: Write provider-isolation and reproducibility tests**

Assert one run constructs exactly one Provider, never fallback/merge; frozen baseline cannot write;
same dataset/config/corpus/protocol hashes reproduce ordered outputs; failures remain errors;
diagnostic single-route results are labelled and cannot be mistaken for runtime hybrid results.
Candidate expansion after the locked holdout is opened invalidates the comparison. Latency runs
obey the pre-registered warm-up/cold-warm/repetition policy.

- [ ] **Step 2: Run tests and confirm failure**

Run:

```powershell
python -m pytest tests/evaluation/retrieval/test_runner_isolation.py -q
```

Expected: FAIL because the runner/scripts do not exist.

- [ ] **Step 3: Implement baseline freeze and experiment runner**

Freeze old provider code revision, corpus/query/config/protocol hashes, ordered results, per-run
latency, intervals, and cost in an immutable report. Candidate manifest schema requires explicit embedding/reranker IDs, dimensions,
chunk sizes/overlap, Dense/BM25 limits, RRF `k`, HNSW/BM25 settings, cutoff, batch, timeout, and
resource observations; it also requires the pre-approved candidate search space, primary/secondary
metrics, slice floors, hard gates and tie-break policy from Plan 01, and rejects missing values or
unapproved candidate IDs.

- [ ] **Step 4: Define the execution-time evidence checkpoint**

Before populating a real candidate manifest, present supported model/provider choices, compatibility
evidence, candidate ranges, and cost/data-handling constraints to the user. Record the user's
approved candidates in versioned configuration. If credentials or approval are absent, stop with
`NOT_CONFIGURED`; unit-test adapters cannot produce an activation report.

- [ ] **Step 5: Run baseline and each approved candidate independently**

Run:

```powershell
python scripts/retrieval/freeze_pgvector_baseline.py --gold-set artifacts/evaluation/retrieval-gold-v1/manifest.json --output artifacts/evaluation/plan04/pgvector-baseline.json
python scripts/retrieval/run_gold_set.py --provider milvus_candidate --gold-set artifacts/evaluation/retrieval-gold-v1/manifest.json --candidate-config artifacts/evaluation/plan04/approved-candidates.json --output-dir artifacts/evaluation/plan04/candidates
```

Expected: commands generate separate signed reports; no candidate list or pass result is assumed by
this plan. Hard-security failures make the candidate ineligible regardless of average quality.

- [ ] **Step 6: Commit harness and evidence template**

```powershell
git add aus-finops-ai-copilot/packages/evaluation/retrieval/runner.py aus-finops-ai-copilot/scripts/retrieval aus-finops-ai-copilot/tests/evaluation/retrieval/test_runner_isolation.py aus-finops-ai-copilot/artifacts/evaluation/retrieval-config-candidates.schema.json aus-finops-ai-copilot/docs/evaluation/plan04-retrieval-experiment.md
git commit -m "feat: evaluate isolated retrieval providers"
```

Actual generated model reports are committed only after privacy review confirms they contain no
source/query text or customer data.

### Task 19: Retire the generic search path and expose controlled policy/administration UI

**Files:**
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/retrieval.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/retrieval_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/policies.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Create: `aus-finops-ai-copilot/apps/web/src/app/admin/official-sources/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/official-sources-api.ts`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_retrieval_legacy_gone.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_policy_routes.py`
- Create: `aus-finops-ai-copilot/apps/web/tests/official-sources.spec.ts`
- Create: `aus-finops-ai-copilot/docs/api/openapi-plan04.json`

- [ ] **Step 1: Write `410 Gone` and no-fallback tests**

Assert legacy POST always returns stable 410 migration response, never embeds/searches/logs query,
and no frontend runtime code calls it.

- [ ] **Step 2: Write policy route and official-source UI tests**

Cover policy upload/status/reprocess/submit/review/suspend/withdraw metadata routes; actor/resource
scope; approval/activation display separation; System Administrator metadata-only allowlist flow;
same-user approval denial; single-admin suspend; no policy/Case bodies in admin UI network payload.

- [ ] **Step 3: Run tests and confirm failure**

Run:

```powershell
python -m pytest apps/api/tests/api/test_retrieval_legacy_gone.py apps/api/tests/api/test_policy_routes.py -q
npm --prefix apps/web run test:e2e -- official-sources.spec.ts
```

Expected: new tests fail because routes/UI do not exist and old search remains active.

- [ ] **Step 4: Implement thin policy routes and retire old service**

Routes call Tasks 4–6 services with trusted actors and version CAS. Replace old Retrieval Service
entry with a tombstone adapter used only by the 410 route; keep legacy pgvector provider callable
only from Task 18 internal evaluation imports.

- [ ] **Step 5: Implement metadata-only System Administrator page**

Show origin/path/status/version/proposal approvals/sync health; allow propose, second-user approve,
suspend, and re-enable request. Do not show snapshot body, policy text, Case links, secrets, or raw
fetch responses. Plan 08 may integrate styling/workspaces without changing these APIs.

- [ ] **Step 6: Run tests, frontend checks, and OpenAPI diff**

Run:

```powershell
python -m pytest apps/api/tests/api/test_retrieval_legacy_gone.py apps/api/tests/api/test_policy_routes.py -q
npm --prefix apps/web run lint
npm --prefix apps/web run typecheck
npm --prefix apps/web run test:e2e -- official-sources.spec.ts
python scripts/export_openapi.py --output docs/api/openapi-plan04.json
python scripts/check_openapi_breaking.py --baseline docs/api/openapi-plan03.json --candidate docs/api/openapi-plan04.json
```

Expected: all commands exit 0; the intentional legacy 410 and documented Plan 04 additions are the
only accepted API changes.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/routers aus-finops-ai-copilot/apps/api/app/services/retrieval_service.py aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/web/src/app/admin/official-sources aus-finops-ai-copilot/apps/web/src/lib/official-sources-api.ts aus-finops-ai-copilot/apps/api/tests/api aus-finops-ai-copilot/apps/web/tests aus-finops-ai-copilot/docs/api
git commit -m "feat: expose governed policy administration"
```

### Task 20: Run end-to-end retrieval security, quality-gate, and failure recovery tests

**Files:**
- Create: `aus-finops-ai-copilot/tests/integration/test_policy_retrieval_pipeline.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_official_sync_pipeline.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_retrieval_bundle_context.py`
- Create: `aus-finops-ai-copilot/tests/security/test_policy_retrieval_isolation.py`
- Create: `aus-finops-ai-copilot/tests/e2e/test_collection_activation_gate.py`
- Create: `aus-finops-ai-copilot/scripts/fault_injection/plan04_retrieval_matrix.py`

- [ ] **Step 1: Encode the acceptance matrix**

Cover legacy quarantine/reprocess; self-review denial; approval/index/activation order; old-version
continuity; same-hash receipt; SSRF/DNS/redirect/size/timeout; changed snapshot manual review;
Dense/BM25/RRF Strong request; every candidate-drop reason; Parent/rerank/coverage; two Attempts/gap;
Bundle privacy/integrity; hydration-time revocation; Collection outage; no pgvector fallback; Alias
two-manager gates; rebuild/rollback; and crash at every durable boundary.

- [ ] **Step 2: Run integration, security, E2E, and fault suites**

Run:

```powershell
docker compose --profile file-safety --profile milvus up -d
python -m pytest tests/integration/test_policy_retrieval_pipeline.py tests/integration/test_official_sync_pipeline.py tests/integration/test_retrieval_bundle_context.py -q
python -m pytest tests/security/test_policy_retrieval_isolation.py -q
python -m pytest tests/e2e/test_collection_activation_gate.py -q
python scripts/fault_injection/plan04_retrieval_matrix.py --assert-recovery
```

Expected: all commands exit 0; no stale/invalid candidate reaches hydrated context and every crash
leaves one auditable, recoverable operation.

- [ ] **Step 3: Run Plans 01–03 protected regressions**

Run:

```powershell
python -m pytest apps/api/tests/security apps/api/tests/conversations apps/api/tests/runs apps/api/tests/attachments apps/api/tests/evidence apps/milvus_worker/tests -q
```

Expected: previously passing protected suites remain green; record equivalent actual paths rather
than silently skipping moved tests.

- [ ] **Step 4: Commit**

```powershell
git add aus-finops-ai-copilot/tests/integration aus-finops-ai-copilot/tests/security aus-finops-ai-copilot/tests/e2e aus-finops-ai-copilot/scripts/fault_injection
git commit -m "test: verify governed hybrid retrieval boundaries"
```

### Task 21: Record ADR, operations, evaluation evidence, and the Plan 04 validation gate

**Files:**
- Create: `aus-finops-ai-copilot/docs/adr/009-policy-lifecycle-and-official-sources.md`
- Modify: `aus-finops-ai-copilot/docs/adr/005-milvus-hybrid-retrieval-index.md`
- Create: `aus-finops-ai-copilot/docs/operations/policy-lifecycle.md`
- Create: `aus-finops-ai-copilot/docs/operations/official-source-sync.md`
- Create: `aus-finops-ai-copilot/docs/operations/retrieval-and-alias.md`
- Create: `aus-finops-ai-copilot/docs/validation/plan04-validation.md`
- Modify: `aus-finops-ai-copilot/README.md`
- Modify: `docs/superpowers/plans/2026-07-27-au-finops-agentic-rag-master-roadmap.md`

- [ ] **Step 1: Document decisions and runbooks**

ADR 009 records policy approval/activation separation, legacy quarantine, two-admin allowlists,
manual changed-snapshot review, and rejected alternatives. Operations cover sync/lease/Watchdog,
suspension, policy activation failure, Collection health, Bundle diagnosis without query text,
rebuild, two-manager Alias activation, rollback, and Kill Switch.

- [ ] **Step 2: Record actual evaluated configuration evidence**

Record exact corpus/Gold/config/code/container/package hashes, selected models only after approval,
all metric/gate outputs, UAT decision, and Alias receipts. If no candidate meets hard security and
approved business thresholds, leave Aliases/integration disabled and state Plan 04 activation is
blocked; do not declare success. Even a passing candidate remains a staged development candidate
until Plan 09 revalidates the aggregate evidence and receives explicit controlled-enablement
approval.

- [ ] **Step 3: Run the full Plan 04 validation gate**

Run:

```powershell
python -m alembic -c apps/api/alembic.ini upgrade head
python -m alembic -c apps/api/alembic.ini downgrade -1
python -m alembic -c apps/api/alembic.ini upgrade head
python -m pytest apps/api/tests/policy apps/api/tests/official_sources apps/api/tests/retrieval apps/worker/tests/policy tests/policy_sources tests/retrieval tests/evaluation/retrieval tests/integration tests/security tests/e2e -q
python -m ruff check apps packages tests scripts/retrieval
python -m mypy apps packages
npm --prefix apps/web run lint
npm --prefix apps/web run typecheck
docker compose --profile file-safety --profile milvus config
```

Expected: every command exits 0. Paste commands, timestamps, exit codes, and concise output into
`docs/validation/plan04-validation.md`; do not claim passing status without the outputs.

- [ ] **Step 4: Update roadmap without overstating later plans**

Mark Plan 04 implemented only when code/tests pass. Mark Milvus candidate/Alias readiness
separately and only after evaluated configuration, three Alias approvals, and UAT; ordinary
development retrieval activation still waits for Plan 09. State that Plan 05 Agent integration,
Plan 06 Draft/Compliance, Plan 07 experience retrieval, Plan 08 full workspaces, and Plan 09 final
operations remain incomplete.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/docs aus-finops-ai-copilot/README.md docs/superpowers/plans/2026-07-27-au-finops-agentic-rag-master-roadmap.md
git commit -m "docs: record plan 04 retrieval delivery"
```

---

## Plan 04 Exit Criteria

- Tenant policy and official snapshot approval/activation, version continuity, suspension,
  withdrawal, and legacy quarantine are enforced and audited.
- Official source administration enforces two-System-Administrator activation, single-admin
  suspension, metadata-only visibility, and SSRF-safe background fetching.
- Three explicit Strong-consistency Collection families are built from PostgreSQL authority; no
  dynamic fields, mixed embedding configs, or direct Agent/frontend writes exist.
- Runtime retrieval uses Milvus Dense + built-in BM25 + native RRF, PostgreSQL candidate validation,
  Parent/neighbor expansion, external Cross-Encoder, and deterministic coverage checks.
- Bundles contain no raw/rewritten query text, and Context Builder revalidates PostgreSQL authority
  at hydration time.
- Policy retrieval stops after two Attempts and emits typed policy gaps.
- pgvector baseline and Milvus candidates run independently on the same Gold Set; hard security is
  pass/fail and no unapproved parameter is activated.
- Each Alias switch has reconciliation, evaluation, hard-security, two distinct Knowledge Manager
  approvals, technical readback, and rollback evidence.
- Legacy public generic search returns 410 and required-domain failure never falls back to pgvector.

## Explicit Deferrals

- Exact embedding/reranker models and all retrieval/chunk/index/runtime thresholds remain
  execution-time evaluated configuration requiring user/UAT approval.
- Plan 05 connects Tool Gateway and the six Agents to these domain contracts.
- Plan 06 turns selected policy results into Policy Evidence/Citations and enforces Draft gates.
- Plan 07 creates and governs candidate Alias readiness for `tenant_experience_chunks`; Plan 09
  owns final controlled development enablement.
- Plan 08 completes unified role workspaces beyond the minimal official-source administration page.
- Production source/network topology, Milvus Cluster, SLO, capacity, backup, and disaster recovery
  remain Plan 09 or a separately approved production design.

## Plan Author Self-Review Checklist

- [ ] Every Plan 04 candidate/test read is Milvus-only and never mixes/falls back to pgvector;
  ordinary development retrieval remains disabled until Plan 09 cutover.
- [ ] Every Milvus candidate is PostgreSQL-validated before content expansion/reranking/context.
- [ ] Approval, activation, source version, applicability date, and Alias gates are deterministic.
- [ ] All raw-query fields/logs are removed from the active path; fingerprints and Attempt provenance
  remain sufficient for audit.
- [ ] Unknown models, parameters, SLOs, and thresholds are experiment inputs, not hidden defaults.
- [ ] Every asynchronous path includes idempotency, lease, heartbeat, crash, cancellation, bounded
  retry, stale-owner CAS, and Watchdog.
- [ ] Alias activation requires two different Knowledge Managers and cannot override hard failures.
- [ ] Old policy documents and generic search are explicitly retired, not silently reused.
- [ ] Later Agent/Draft/experience/UI/production work is not claimed complete.
- [ ] Implementation remains blocked until all nine plans and cross-plan review are approved.
