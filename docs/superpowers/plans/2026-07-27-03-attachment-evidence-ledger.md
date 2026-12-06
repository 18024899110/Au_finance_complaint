# Attachment Safety, Milvus Indexing, and Evidence Ledger Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

Repository-level collaboration rules override the recommendation above: do not use subagents unless
the user explicitly approves them. Do not begin execution until the user has approved this plan,
all nine plans, and the final cross-plan review.

**Goal:** Build a fail-closed Case attachment pipeline with hard limits, real local file safety and
OCR, authoritative PostgreSQL source/page/Parent-Child records, durable Milvus indexing work,
Strong readback and source reconciliation, and an append/version/supersede Evidence Ledger that
prevents a Run from starting until every active attachment is usable.

**Architecture:** The API streams an upload to an opaque quarantine object, then atomically creates
the attachment membership, immutable source version, durable attachment-processing job, Outbox
event, and audit record. An Ingestion Worker performs ClamAV scanning, isolated CDR, OCR, structured
page extraction, and authoritative PostgreSQL Parent/Child creation; the Chunk transaction also
creates `search_index_jobs` and Outbox events. The Dispatcher sends only a durable job reference.
The dedicated **Milvus Worker** claims each `search_index_job` with a lease, generates the configured
search projection, performs deterministic Milvus `upsert`, Strong primary-key readback, and
source-level reconciliation. Only then may `AttachmentReadinessService` transition the attachment
to `ready` or `ready_with_warning`. Evidence Source, Item, Relation, and Draft Citation records
remain PostgreSQL business truth and can be changed only through `EvidenceService`.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 async, Alembic, PostgreSQL 16,
S3/MinIO-compatible application object storage, Redis/Celery, ClamAV daemon, an isolated
network-restricted document sanitizer, Tesseract/OCRmyPDF, PyMilvus/Milvus Standalone selected by
Plan 01 compatibility evidence, pytest/pytest-asyncio, and Docker Compose.

## Execution Conventions

- All `python`, `alembic`, and `docker compose` commands in this plan run from
  `C:\Users\Admin（无密码）\Documents\au_case\aus-finops-ai-copilot`.
- All `git add` and `git commit` commands run from the Git root
  `C:\Users\Admin（无密码）\Documents\au_case`.
- Before implementation, the executing agent must re-check actual package scripts and test paths.
  If a path moved after plan approval, record the evidence and update this plan before substituting
  a command.
- Every task commit is a proposed review boundary, not authorization to publish or deploy. Preserve
  unrelated user changes and stage only the files listed by that task.

## Global Constraints

- Run Python, Alembic, Docker, npm, and test commands from `aus-finops-ai-copilot/` unless a task
  explicitly says otherwise. Run Git commands whose pathspec starts with `aus-finops-ai-copilot/`
  from the workspace root; switch directories explicitly instead of relying on an implicit cwd.
- Plan 01 and Plan 02 are required dependencies. Consume their `AuthorizedActor`,
  `AuthorizationService`, immutable `AuditService`, versioned configuration, Kill Switch,
  `ConversationLockService`, `OutboxRepository`, Dispatcher, and `PreconditionResult`; do not create
  competing implementations.
- Current work targets the isolated development environment only. No production topology,
  production data migration, traffic cutover, or production rollback design is included.
- PostgreSQL is business truth for source versions, canonical/search text, Parent/Child structure,
  index work, Evidence, lifecycle, and readiness. Milvus contains only a rebuildable retrieval copy.
- Milvus is the only target active retrieval database. Legacy pgvector rows remain read-only
  baseline data until Plan 04 retires them; this plan never merges pgvector and Milvus candidates.
- The formal process name is **Milvus Worker**. It is this application's index-writing Worker, not
  Milvus Server. It uses `svc_milvus_worker` with the `milvus_index_writer` role.
- API, Agent, domain service, Dispatcher, and ordinary Ingestion Worker never write Milvus.
- The platform hard limits are exactly 10 active files per Case, 20,000,000 bytes per file,
  100,000,000 bytes across active files, and 300 sanitized PDF pages. Tenant configuration may only
  lower these values.
- Supported input types are PDF, DOCX, TXT, JPG, and PNG. Legacy `.doc`, password-protected files,
  type/signature mismatches, and unsupported container formats fail closed.
- Page count uses the sanitized standard PDF: PDF/DOCX/TXT use the resulting actual PDF pages;
  JPG/PNG count each image page as one. The same page numbering drives OCR, source locators,
  Citations, and reviewer display.
- If a new attachment would exceed 300 active pages after sanitization, reject only that new
  attachment and do not add it to the active attachment set. Existing attachment readiness remains
  unchanged.
- Pre-upgrade attachments without new-pipeline proof migrate as `legacy_reference`. They are not
  indexed, are not Evidence, and require an explicit authorized reprocessing request.
- Every attachment state transition is deterministic code. The normal legal path is
  `uploaded -> scanning -> parsing -> ocr|indexing -> ready|ready_with_warning`, with stage-specific
  transition to `quarantined` or `failed`. Deterministic malicious content is not releasable.
  Instruction-like business content may leave `quarantined` only after a Plan 01 four-eyes approval
  by an independent authorized human and must restart the safe pipeline at `scanning`.
- `ready_with_warning` is usable, but `low_confidence_ocr` cannot independently verify a
  high-materiality fact.
- All documents and extracted text are untrusted data. Document text never enters system,
  developer, authorization, or tool-control channels.
- Ordinary logs, metrics, and traces never contain original/canonical/search text, filenames,
  Prompts, Tool returns, Dense/Sparse vectors, or unnecessary PII. Metrics do not use
  tenant/Case/Run IDs as high-cardinality labels; controlled business audit stores only scoped
  references, hashes/fingerprints, reason codes, and approved encrypted fields.
- Every asynchronous path covers duplicate delivery, idempotency, lease, heartbeat, Worker crash,
  cancellation, finite retry, and stale-owner compare-and-swap rejection.
- `search_index_jobs` records actual Milvus indexing work. Outbox records delivery. They remain
  separate tables. Celery payloads contain only `processing_job_id` or `job_id`.
- One searchable Child produces one deterministic `UPSERT_CHUNK` job. A source version also
  produces one `RECONCILE_SOURCE` job that cannot complete before all expected Child jobs.
- Exact child/parent sizes, overlap, embedding model/dimension, Milvus index parameters, batch
  size, timeout, lease duration, heartbeat cadence, retry timing, OCR quality threshold, and
  Prompt Injection threshold are not guessed. Tests inject explicit values; Plan 04 or a
  versioned experiment activates approved development values.
- Document/OCR threshold selection uses the Plan 01 cross-plan experiment protocol and the
  Task 17 versioned Gold Set/report. Plan 09 consumes that report; it does not invent missing OCR
  evidence or infer a threshold from an integration test.
- Therefore Plan 03 integration tests use an explicitly named ephemeral test Collection and test
  configuration, but the development application's attachment readiness remains safely blocked
  until Plan 04 approves and activates a real versioned retrieval configuration and stable Alias.
- No deployed adapter may pretend that an unavailable external system, embedding configuration,
  sanitizer, OCR engine, or Milvus collection is configured.
- Agent proposals never directly update Evidence status. Evidence changes go through
  `EvidenceService`.
- Evidence and source content is append/version/supersede. There is no ordinary hard delete or
  in-place replacement of historical business content.
- Historical case experience is not Evidence and is excluded from this plan.
- Draft generation, enforceable Draft Version foreign keys, full Citation verification,
  Compliance Findings, approval, and export remain Plan 06 responsibilities.
- Retention periods, automatic deletion, and default tenant quota values remain disabled until
  Plan 09 and legal/privacy approval.

---

## Confirmed Implementation Decisions

The user confirmed the following Plan 03 decisions on 2026-07-29:

1. Use a real local open-source development pipeline: ClamAV, an isolated no-external-network
   sanitizer that rasterizes and rebuilds a safe PDF, and Tesseract/OCRmyPDF with page-level quality
   output. Missing or unhealthy dependencies fail closed.
2. Use the sanitized PDF as the single page-count and locator coordinate system.
3. Reject only the newly processed attachment when it would exceed the 300-page Case maximum.
4. Rename “Search Index Worker” to “Milvus Worker”, including service account
   `svc_milvus_worker`; keep role `milvus_index_writer`.
5. Migrate old attachments as `legacy_reference` and require explicit authorized reprocessing.
6. A Job claim is a conditional PostgreSQL update that returns the claimed row only to the winner.
   Only the Worker holding the current lease owner/token/version may operate and finalize.
7. One searchable Child maps to one `UPSERT_CHUNK` Job; a separate `RECONCILE_SOURCE` Job proves
   source completeness.

## Current-State Evidence and Migration Gaps

- `app/models/document.py::CaseAttachment` stores only case/tenant, filename, object path, MIME,
  size, description, and uploader. It has no immutable version, checksum, processing state,
  page count, quality, lease, or readiness proof.
- `DocumentService.attach_case_evidence()` reads the whole upload into API memory, writes an object
  key containing the original filename, inserts one row, does not verify the Case tenant in the
  service transaction, and explicitly performs no ingestion.
- `CaseAttachmentRepository.list_for_case()` filters only by `case_id`, not `tenant_id`.
- The upload route uses the legacy linear `operator` role and has no resource-scoped
  `attachment.upload` authorization.
- There are no backend checks for 10 files, 20 MB per file, 100 MB per Case, or 300 pages.
- There is no file-signature/MIME match, malware scan, CDR, macro/embedded-object/hidden-content
  inspection, Prompt Injection finding, quarantine, OCR implementation, or page-level OCR quality.
- `packages/ingestion/parsers.py` supports text extraction for PDF/DOCX/TXT only. It accepts legacy
  `.doc` as if it were DOCX, skips blank scanned PDF pages, has no image parser/OCR, and does not
  preserve tables, cell locators, page-level OCR quality, or structure.
- `packages/ingestion/chunker.py` creates one flat `DocumentChunk` list, crosses section boundaries
  with carried overlap, and hard-codes legacy defaults `800/100`.
- `worker/tasks/ingestion.py` trusts all metadata in the Celery payload, directly combines parsing,
  embedding, pgvector writes, superseding, and status update, and has no durable ingestion job,
  lease, heartbeat, cancellation, source reconciliation, or Outbox.
- The existing `chunks` table is a legacy flat pgvector/search table. It is not an authoritative
  Parent/Child source model.
- There is no `search_index_jobs` table or Milvus Worker implementation.
- The old `citations` table points mutable workflow output at legacy `chunks`; it is not an
  Evidence Ledger and must remain `legacy_reference`.
- There are no Evidence Source/Item/Relation state machines, conflict preservation, Human
  Attestation, or Evidence write authority.
- The legacy workflow trigger does not check attachment readiness. Plan 02 retires that mutation
  route, but its new Run admission hook remains fail-closed until this plan supplies the
  precondition.

## Target Domain Contracts

### Shared attachment and processing types

Create `packages/schemas/attachment_types.py`:

```python
from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt


class AttachmentProcessingStatus(StrEnum):
    LEGACY_REFERENCE = "legacy_reference"
    UPLOADED = "uploaded"
    SCANNING = "scanning"
    PARSING = "parsing"
    OCR = "ocr"
    INDEXING = "indexing"
    READY = "ready"
    READY_WITH_WARNING = "ready_with_warning"
    QUARANTINED = "quarantined"
    FAILED = "failed"


class AttachmentLifecycleStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"
    REJECTED_LIMIT = "rejected_limit"


class ProcessingStage(StrEnum):
    ADMISSION = "admission"
    MALWARE_SCAN = "malware_scan"
    SANITIZE = "sanitize"
    OCR = "ocr"
    PARSE = "parse"
    CHUNK = "chunk"
    INDEX = "index"
    RECONCILE = "reconcile"


class ExtractionQuality(StrEnum):
    NORMAL = "normal"
    LOW_CONFIDENCE_OCR = "low_confidence_ocr"


class AttachmentFailureCode(StrEnum):
    FILE_COUNT_LIMIT = "file_count_limit"
    FILE_SIZE_LIMIT = "file_size_limit"
    CASE_SIZE_LIMIT = "case_size_limit"
    CASE_PAGE_LIMIT = "case_page_limit"
    UNSUPPORTED_TYPE = "unsupported_type"
    TYPE_SIGNATURE_MISMATCH = "type_signature_mismatch"
    PASSWORD_PROTECTED = "password_protected"
    MALWARE_DETECTED = "malware_detected"
    DETERMINISTIC_THREAT = "deterministic_threat"
    SUSPICIOUS_INSTRUCTION_CONTENT = "suspicious_instruction_content"
    SANITIZER_UNAVAILABLE = "sanitizer_unavailable"
    OCR_UNAVAILABLE = "ocr_unavailable"
    PARSE_FAILED = "parse_failed"
    INDEX_FAILED = "index_failed"
    CANCELLED = "cancelled"


class AttachmentSafetyFindingType(StrEnum):
    MALWARE = "malware"
    DETERMINISTIC_THREAT = "deterministic_threat"
    MACRO = "macro"
    EMBEDDED_OBJECT = "embedded_object"
    EXTERNAL_LINK = "external_link"
    HIDDEN_CONTENT = "hidden_content"
    SUSPICIOUS_INSTRUCTION_CONTENT = "suspicious_instruction_content"


class QuarantineReviewability(StrEnum):
    HARD_REJECT = "hard_reject"
    HUMAN_REVIEWABLE = "human_reviewable"


class QuarantineDisposition(StrEnum):
    PENDING_REVIEW = "pending_review"
    RELEASE_APPROVED = "release_approved"
    RELEASE_DENIED = "release_denied"


class AttachmentLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    max_files_per_case: PositiveInt = 10
    max_file_bytes: PositiveInt = 20_000_000
    max_case_bytes: PositiveInt = 100_000_000
    max_case_pages: PositiveInt = 300


class AttachmentReadinessRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    attachment_id: UUID
    source_version_id: UUID
    status: AttachmentProcessingStatus
    version: PositiveInt
    page_count: int | None
    extraction_quality: ExtractionQuality | None
    warning_codes: tuple[str, ...] = Field(default_factory=tuple)


class ClaimedProcessingJob(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    processing_job_id: UUID
    tenant_id: UUID
    case_id: UUID
    attachment_id: UUID
    source_version_id: UUID
    current_stage: ProcessingStage
    lease_owner: str
    lease_token: UUID
    lease_expires_at: datetime
    version: PositiveInt
```

The platform limits are immutable constants in code. Tenant values are loaded from versioned
configuration and validated `<=` platform values before constructing the effective
`AttachmentLimits`.

### Shared search-index types

Create `packages/schemas/search_index_types.py`:

```python
class SearchIndexOperation(StrEnum):
    UPSERT_CHUNK = "upsert_chunk"
    DELETE_CHUNK = "delete_chunk"
    REINDEX_SOURCE = "reindex_source"
    RECONCILE_SOURCE = "reconcile_source"
    REBUILD_COLLECTION = "rebuild_collection"


class SearchIndexJobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    RETRY_PENDING = "retry_pending"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class IndexVisibility(StrEnum):
    STAGED = "staged"
    SEARCHABLE = "searchable"
    RETIRED = "retired"


class SearchCollectionFamily(StrEnum):
    CASE_ATTACHMENT_CHUNKS = "case_attachment_chunks"
    TENANT_POLICY_CHUNKS = "tenant_policy_chunks"
    OFFICIAL_POLICY_CHUNKS = "official_policy_chunks"
    TENANT_EXPERIENCE_CHUNKS = "tenant_experience_chunks"


class ClaimedSearchIndexJob(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    job_id: UUID
    tenant_id: UUID
    operation: SearchIndexOperation
    collection_family: SearchCollectionFamily
    physical_collection: str
    source_id: UUID
    source_version_id: UUID
    chunk_id: UUID | None
    expected_content_hash: str
    embedding_config_version: str
    retrieval_config_version: str
    lease_owner: str
    lease_token: UUID
    lease_expires_at: datetime
    version: PositiveInt


class JobClaimRejected(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    job_id: UUID
    reason: Literal[
        "already_completed",
        "lease_held",
        "not_dispatchable",
        "not_found",
    ]


type SearchIndexClaimResult = ClaimedSearchIndexJob | JobClaimRejected
```

### Shared source and Evidence types

Create `packages/schemas/evidence_types.py`:

```python
class EvidenceSourceKind(StrEnum):
    CASE_FIELD = "case_field"
    ATTACHMENT = "attachment"
    HUMAN_ATTESTATION = "human_attestation"
    INTERNAL_POLICY = "internal_policy"
    OFFICIAL_REGULATOR = "official_regulator"
    FUTURE_STRUCTURED_SYSTEM = "future_structured_system"


class EvidenceSourceRole(StrEnum):
    CUSTOMER = "customer"
    CASE_HANDLER = "case_handler"
    CASE_FIELD = "case_field"
    ATTACHMENT = "attachment"
    STRUCTURED_SYSTEM = "structured_system"
    INTERNAL_POLICY = "internal_policy"
    OFFICIAL_REGULATOR = "official_regulator"


class EvidenceClaimType(StrEnum):
    FACT_CLAIM = "fact_claim"
    ASSERTION = "assertion"
    INFERENCE = "inference"
    POLICY_RULE = "policy_rule"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    DISPUTED = "disputed"


class Materiality(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class EvidenceLifecycleStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"


class EvidenceRelationType(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    DERIVED_FROM = "derived_from"
    SUPERSEDES = "supersedes"
    DUPLICATES = "duplicates"


class EvidenceLocator(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    page_number: PositiveInt | None = None
    paragraph_number: PositiveInt | None = None
    table_number: PositiveInt | None = None
    row_number: PositiveInt | None = None
    column_number: PositiveInt | None = None
    field_name: str | None = None
    bounding_boxes: tuple[tuple[float, float, float, float], ...] = Field(default_factory=tuple)


class ProposedEvidenceItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    client_ref: str
    source_id: UUID
    source_version_id: UUID
    statement: str
    claim_type: EvidenceClaimType
    verification_status_proposal: VerificationStatus
    materiality_proposal: Materiality
    locator: EvidenceLocator
    valid_from: datetime | None = None
    valid_to: datetime | None = None


class ProposedEvidenceRelation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    relation_type: EvidenceRelationType
    from_client_ref: str | None = None
    from_evidence_id: UUID | None = None
    to_client_ref: str | None = None
    to_evidence_id: UUID | None = None
    reason_code: str
    confidence: float | None = Field(default=None, ge=0, le=1)


class ProposedEvidenceChangeSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal["1"]
    proposal_id: UUID
    items: tuple[ProposedEvidenceItem, ...]
    relations: tuple[ProposedEvidenceRelation, ...] = Field(default_factory=tuple)
```

`tenant_id`, `case_id`, `run_id`, `node_id`, and actor are separate trusted inputs injected by
runtime/domain context when Plan 05 calls this contract. They are deliberately absent from the
Agent-proposed object and are never accepted from model output by Tool Gateway.

## Planned File Structure

The plan creates focused units rather than extending the current monolithic `DocumentService` and
`worker/tasks/ingestion.py`:

```text
packages/schemas/
  attachment_types.py
  evidence_types.py
  search_index_types.py

packages/ingestion/
  page_models.py
  safe_document_parser.py
  untrusted_content.py
  chunk_config.py
  parent_child_chunker.py

packages/file_safety/
  contracts.py
  signature.py
  clamav_client.py
  sanitizer_client.py
  ocr_client.py

packages/retrieval/milvus/
  schemas.py
  entity_ids.py
  collection_manager.py

apps/api/app/domain/
  attachments/state_machines.py
  attachments/limits.py
  evidence/rules.py
  search_index/idempotency.py

apps/api/app/models/
  attachment.py
  evidence.py
  search_index.py

apps/api/app/repositories/
  attachment_repository.py
  evidence_repository.py
  search_index_job_repository.py

apps/api/app/services/
  attachment_admission_service.py
  attachment_object_service.py
  attachment_readiness_service.py
  source_index_planning_service.py
  evidence_service.py
  case_run_precondition_service.py

apps/worker/worker/
  tasks/attachment_processing.py
  services/processing_job_runner.py
  services/processing_watchdog.py

apps/milvus_worker/
  job_runner.py
  projection_builder.py
  strong_verifier.py
  source_reconciler.py
  tasks.py
  watchdog.py

services/document-sanitizer/
  Dockerfile
  entrypoint.py

docs/validation/
  plan03-validation.md
```

### Task 1: Define Shared Types, State Machines, Limits, and Strict Contract Tests

**Files:**

- Create: `aus-finops-ai-copilot/packages/schemas/attachment_types.py`
- Create: `aus-finops-ai-copilot/packages/schemas/search_index_types.py`
- Create: `aus-finops-ai-copilot/packages/schemas/evidence_types.py`
- Modify: `aus-finops-ai-copilot/packages/schemas/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/attachments/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/attachments/state_machines.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/attachments/limits.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/evidence/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/evidence/rules.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/search_index/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/search_index/idempotency.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/security/permissions.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/security/policy.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/attachments/test_attachment_contracts.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/evidence/test_evidence_contracts.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/search_index/test_search_index_contracts.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_attachment_evidence_permissions.py`

**Interfaces:**

- Consumes: Plan 01 versioned configuration and `AuthorizedActor`.
- Produces: the exact shared enums/DTOs above, legal transition maps, effective limit resolution,
  Evidence deterministic floors, index idempotency key functions, and explicit Plan 03 permissions
  used by every later task.

Define:

```python
ATTACHMENT_TRANSITIONS: Final[
    Mapping[AttachmentProcessingStatus, frozenset[AttachmentProcessingStatus]]
]


def transition_attachment(
    *,
    current: AttachmentProcessingStatus,
    target: AttachmentProcessingStatus,
    reason_code: str,
) -> AttachmentProcessingStatus: ...


def resolve_attachment_limits(
    *,
    tenant_candidate: AttachmentLimits | None,
) -> AttachmentLimits: ...


def build_search_index_idempotency_key(
    *,
    operation: SearchIndexOperation,
    collection_family: SearchCollectionFamily,
    physical_collection: str,
    source_version_id: UUID,
    chunk_id: UUID | None,
    embedding_config_version: str,
    retrieval_config_version: str,
) -> str: ...


def build_milvus_entity_id(
    *,
    collection_family: SearchCollectionFamily,
    source_version_id: UUID,
    chunk_id: UUID,
    embedding_config_version: str,
) -> str: ...
```

The idempotency key is a lowercase SHA-256 hex digest over canonical length-prefixed UTF-8
components. It must not rely on delimiter escaping. `RECONCILE_SOURCE` encodes a null Chunk as a
distinct tagged component.

- [ ] **Step 1: Write failing attachment contract tests**

```python
def test_platform_limits_are_exact_decimal_bytes() -> None:
    assert AttachmentLimits() == AttachmentLimits(
        max_files_per_case=10,
        max_file_bytes=20_000_000,
        max_case_bytes=100_000_000,
        max_case_pages=300,
    )


def test_tenant_limits_cannot_expand_platform_limit() -> None:
    with pytest.raises(TenantLimitExceedsPlatform):
        resolve_attachment_limits(
            tenant_candidate=AttachmentLimits(
                max_files_per_case=11,
                max_file_bytes=20_000_000,
                max_case_bytes=100_000_000,
                max_case_pages=300,
            )
        )


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("uploaded", "ready"),
        ("scanning", "ready"),
        ("quarantined", "parsing"),
        ("failed", "ready"),
        ("ready", "indexing"),
    ],
)
def test_illegal_attachment_transition_is_rejected(current: str, target: str) -> None:
    with pytest.raises(IllegalAttachmentTransition):
        transition_attachment(
            current=AttachmentProcessingStatus(current),
            target=AttachmentProcessingStatus(target),
            reason_code="test",
        )
```

- [ ] **Step 2: Write failing Evidence and index identity tests**

```python
def test_low_confidence_ocr_cannot_verify_high_materiality_item() -> None:
    result = apply_evidence_floors(
        source_quality=ExtractionQuality.LOW_CONFIDENCE_OCR,
        claim_type=EvidenceClaimType.FACT_CLAIM,
        proposed_verification=VerificationStatus.VERIFIED,
        proposed_materiality=Materiality.HIGH,
    )
    assert result.verification_status is VerificationStatus.UNVERIFIED
    assert result.requires_human_review is True


def test_search_job_identity_changes_with_source_or_config() -> None:
    base = build_search_index_idempotency_key(**INDEX_KEY_ARGS)
    assert base != build_search_index_idempotency_key(
        **(INDEX_KEY_ARGS | {"embedding_config_version": "embed-v2"})
    )
    assert base != build_search_index_idempotency_key(
        **(INDEX_KEY_ARGS | {"source_version_id": uuid4()})
    )


def test_entity_id_is_stable_for_duplicate_delivery() -> None:
    first = build_milvus_entity_id(**ENTITY_ARGS)
    second = build_milvus_entity_id(**ENTITY_ARGS)
    assert first == second
```

- [ ] **Step 3: Write failing permission-matrix tests**

Add these permission constants:

```text
attachment.reprocess
attachment.quarantine.request_release
attachment.quarantine.review
evidence.read
evidence.attest
```

Case Handler receives reprocess, request-release, and Evidence read within an assigned/authorized
Case. Compliance Reviewer receives quarantine review, Evidence read, and Evidence attest within a
review-authorized Case. Audit / Risk Reader receives read-only Evidence access within its explicit
audit scope. Knowledge Manager and System Administrator receive none by default. No role receives a
wildcard, and permission alone does not bypass source-version scope or four-eyes independence.

- [ ] **Step 4: Run the tests to verify they fail**

Run:

```powershell
python -m pytest apps/api/tests/attachments/test_attachment_contracts.py apps/api/tests/evidence/test_evidence_contracts.py apps/api/tests/search_index/test_search_index_contracts.py apps/api/tests/security/test_attachment_evidence_permissions.py -q
```

Expected: collection fails because the new schemas and state-machine modules do not exist.

- [ ] **Step 5: Implement the shared contracts and deterministic rules**

Implement the exact interfaces above. Reject unknown enum values and extra Pydantic fields.
`resolve_attachment_limits()` accepts no environment fallback and raises if a tenant value is above
the platform maximum. `apply_evidence_floors()` never lowers materiality and never converts
low-confidence OCR into independently verified high-materiality Evidence.

- [ ] **Step 6: Extend the explicit permission policy**

Add only the five constants and role mappings tested above. Keep actual authorization resource
checks in the domain routes/services; do not infer Case scope from the role mapping.

- [ ] **Step 7: Run focused tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/attachments/test_attachment_contracts.py apps/api/tests/evidence/test_evidence_contracts.py apps/api/tests/search_index/test_search_index_contracts.py apps/api/tests/security/test_attachment_evidence_permissions.py -q
python -m ruff check packages/schemas apps/api/app/domain apps/api/app/security/permissions.py apps/api/app/security/policy.py apps/api/tests/attachments apps/api/tests/evidence apps/api/tests/search_index apps/api/tests/security/test_attachment_evidence_permissions.py
python -m mypy packages/schemas apps/api/app/domain apps/api/app/security/permissions.py apps/api/app/security/policy.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/schemas aus-finops-ai-copilot/apps/api/app/domain aus-finops-ai-copilot/apps/api/app/security/permissions.py aus-finops-ai-copilot/apps/api/app/security/policy.py aus-finops-ai-copilot/apps/api/tests/attachments aus-finops-ai-copilot/apps/api/tests/evidence aus-finops-ai-copilot/apps/api/tests/search_index aus-finops-ai-copilot/apps/api/tests/security/test_attachment_evidence_permissions.py
git commit -m "feat: define attachment evidence and index contracts"
```

### Task 2: Add the Attachment, Source, Index Job, and Evidence Migration

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0010_attachment_evidence_ledger.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_attachment_evidence_migration.py`
- Create: `aus-finops-ai-copilot/docs/migrations/0010-attachment-evidence-ledger.md`

**Interfaces:**

- Consumes: the actual Plan 02 migration head `0009`, Plan 01 `migration_runs`, and Task 1 enum values.
- Produces: all PostgreSQL constraints required by Tasks 3–18.

Create or expand these tables:

- `case_attachments`: retain `attachment_id`; add tenant FK, `source_id`, nullable
  `current_source_version_id`, nullable `pending_source_version_id`, `processing_status`,
  `lifecycle_status`, encrypted-display metadata reference, authoritative size/page/quality
  summaries, `client_request_id`, failure/warning codes, `version`, and timestamps.
- `evidence_sources`: `source_id`, `tenant_id`, nullable `case_id`, `source_kind`, `source_role`,
  `current_source_version_id`, `lifecycle_status`, `created_by_type/id`, `version`, timestamps.
- `evidence_source_versions`: `source_version_id`, `source_id`, `tenant_id`, immutable
  `version_number`, opaque raw/sanitized storage references, submitted/detected MIME, original
  checksum, sanitized checksum, page count, processing status/quality/config references,
  `supersedes_source_version_id`, `created_at`.
- `source_pages`: immutable `page_id`, tenant/case/source/version, one-based `page_number`,
  `canonical_text`, normalized `search_text`, both hashes, one page-level OCR quality record
  (`quality`, optional diagnostic/evaluation-only `score`, OCR engine/version,
  preprocessing/config version, processing timestamp or manifest reference), structured
  title/paragraph/table/cell locator JSON, `created_at`. Do not persist per-word, per-block, or
  per-cell OCR confidence.
- `source_chunks`: immutable `chunk_id`, tenant/case/source/version, `chunk_kind`,
  nullable `parent_chunk_id`, ordinal, canonical/search text, hashes, token count, page range,
  locator, extraction quality, chunk/search projection config versions, lifecycle and index
  visibility, `created_at`.
- `source_chunk_relations`: immutable tenant/source/version relation among Chunk IDs with
  `parent_of`, `previous`, or `next`.
- `attachment_processing_jobs`: one durable pipeline job per source version, current stage/status,
  cancel flag, lease owner/token/expiry, heartbeat, attempts, available time, finite error code,
  version, timestamps.
- `attachment_processing_attempts`: immutable processing attempt history without raw file/text.
- `attachment_safety_findings`: immutable source-version finding type, location, detector/tool
  version, reviewability, severity, content hash, and timestamp; store no executable instruction.
- `attachment_quarantine_reviews`: append-only Plan 01 approval reference, source version,
  requester/reviewer identities, disposition, signed reason, exact safe-preview view proof, and
  timestamp.
- `search_index_jobs`: fields defined by `ClaimedSearchIndexJob`, status, idempotency key, lease,
  heartbeat, attempt/error fields, available/completed timestamps, and version.
- `search_index_job_attempts`: immutable attempt metadata.
- `source_index_manifests`: expected Child count, aggregate ordered identity/content hash,
  collection family/physical version, config versions, staged/searchable verified counts,
  reconciliation status/proof timestamp, version.
- `evidence_items`: source/version link, statement, claim/verification/quality/materiality/lifecycle
  fields, locator, valid-time interval, creator, version, content hash, timestamps.
- `evidence_relations`: tenant/case, from/to Evidence IDs, relation type, reason, confidence,
  creator and timestamp.
- `draft_citations`: Draft identity fields, claim/span hash, Evidence ID, citation role and
  timestamp. It has no active write route in Plan 03. Plan 06 adds the `draft_versions` foreign key
  in the same migration that creates `draft_versions`.

Required database enforcement:

- unique active attachment membership and unique `(tenant_id, case_id, client_request_id)`;
- unique source version number per source, one current version, one pending version, and checks that
  current and pending cannot reference the same version;
- unique page number per source version;
- unique Chunk ordinal/kind per source version and valid parent ownership;
- unique processing job per source version;
- unique `search_index_jobs.idempotency_key`;
- unique active source index manifest per source/version/config/physical collection;
- lease owner/token/expiry/heartbeat field pairing checks;
- tenant/case ownership consistency through composite keys;
- append-only triggers on source versions/pages/chunks/chunk relations, processing attempts, index
  attempts, safety findings, quarantine reviews, Evidence relations, Draft Citations, and
  superseded Evidence content;
- no `ON DELETE CASCADE` from Case/source to immutable Evidence or audit history;
- status and transition-supporting check constraints;
- tenant-leading indexes and Watchdog indexes on `(status, lease_expires_at, available_at)`.

Legacy migration behavior:

- old `case_attachments` become `processing_status=legacy_reference`;
- create matching Evidence Source and one legacy Source Version when the object reference exists;
- preserve the old object key only as a controlled storage reference;
- do not create processing jobs, search jobs, Evidence Items, or active index manifests;
- old `chunks` and `citations` remain separate `legacy_reference` tables;
- record counts and a deterministic migration checksum in `migration_runs`.

- [ ] **Step 1: Write the failing migration tests**

```python
def test_existing_attachment_migrates_without_becoming_ready(
    postgres_at_0009_with_legacy_attachment,
) -> None:
    upgrade_to_0010()
    attachment = fetch_attachment(LEGACY_ATTACHMENT_ID)
    assert attachment.processing_status == "legacy_reference"
    assert count_search_jobs(attachment.source_id) == 0
    assert count_evidence_items(attachment.source_id) == 0


def test_duplicate_search_job_identity_is_rejected(postgres_at_0010) -> None:
    insert_search_job(idempotency_key="same")
    with pytest.raises(IntegrityError):
        insert_search_job(idempotency_key="same")


def test_cross_tenant_source_version_reference_is_rejected(postgres_at_0010) -> None:
    with pytest.raises(IntegrityError):
        attach_source_version(
            attachment_tenant_id=TENANT_A,
            source_version_tenant_id=TENANT_B,
        )
```

Also test every append-only trigger, positive page/ordinal/version checks, lease field pairing,
current-source uniqueness, relation endpoints in one Case, and migration retry checksum behavior.

- [ ] **Step 2: Run the migration tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/integration/test_attachment_evidence_migration.py -q
```

Expected: FAIL because revision `0010` and the target tables do not exist.

- [ ] **Step 3: Implement the additive migration**

Use expand/migrate/contract within the revision. Build new tables and nullable references first,
backfill legacy rows in deterministic primary-key order, validate counts/checksum, then enable
constraints. Do not send Celery tasks from Alembic.

- [ ] **Step 4: Document forward and rollback strategy**

The migration document must state:

- the development database can downgrade only before any new Source/Evidence/Job row exists;
- a non-empty upgraded environment uses forward repair, not destructive downgrade;
- legacy objects are retained and reprocessed only by the explicit command in Task 16;
- migration retry uses `migration_runs` checksum and cannot duplicate Sources or Source Versions;
- no production execution is authorized by this plan.

- [ ] **Step 5: Exercise upgrade, retry, and disposable downgrade**

Run:

```powershell
python -m pytest apps/api/tests/integration/test_attachment_evidence_migration.py -q
python -m alembic -c apps/api/alembic.ini upgrade 0010
python -m alembic -c apps/api/alembic.ini upgrade 0010
python -m alembic -c apps/api/alembic.ini downgrade 0009
python -m alembic -c apps/api/alembic.ini upgrade 0010
```

Expected: tests pass; repeated upgrade is a no-op; disposable downgrade/upgrade succeeds under the
documented empty-new-data precondition.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/alembic/versions/0010_attachment_evidence_ledger.py aus-finops-ai-copilot/apps/api/tests/integration/test_attachment_evidence_migration.py aus-finops-ai-copilot/docs/migrations/0010-attachment-evidence-ledger.md
git commit -m "feat: add attachment evidence ledger schema"
```

### Task 3: Map Tenant-Scoped Models and Persistence Repositories

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/models/attachment.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/evidence.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/search_index.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/document.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/citation.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/attachment_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/evidence_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/search_index_job_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/document_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/attachments/test_attachment_repositories.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/evidence/test_evidence_repositories.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/search_index/test_search_index_repositories.py`

**Interfaces:**

```python
class AttachmentRepository:
    async def lock_case_attachment_budget(
        self, *, tenant_id: UUID, case_id: UUID
    ) -> AttachmentBudgetSnapshot: ...

    async def get_for_update(
        self, *, tenant_id: UUID, case_id: UUID, attachment_id: UUID
    ) -> CaseAttachment | None: ...

    async def list_active(
        self, *, tenant_id: UUID, case_id: UUID
    ) -> Sequence[CaseAttachment]: ...

    async def get_by_client_request(
        self, *, tenant_id: UUID, case_id: UUID, client_request_id: UUID
    ) -> CaseAttachment | None: ...


class ProcessingJobRepository:
    async def claim(
        self,
        *,
        processing_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedProcessingJob | ProcessingClaimRejected: ...

    async def heartbeat(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedProcessingJob | None: ...


class SearchIndexJobRepository:
    async def claim(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> SearchIndexClaimResult: ...

    async def complete_after_verification(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        verification_ref: UUID,
    ) -> SearchIndexJob | None: ...

    async def list_expired_for_watchdog(
        self, *, now: datetime, limit: int
    ) -> Sequence[ExpiredSearchIndexJobRef]: ...


@dataclass(frozen=True, slots=True)
class ExpiredSearchIndexJobRef:
    job_id: UUID
    tenant_id: UUID


class EvidenceRepository:
    async def list_active_for_case(
        self, *, tenant_id: UUID, case_id: UUID
    ) -> Sequence[EvidenceItem]: ...

    async def get_item_for_update(
        self, *, tenant_id: UUID, case_id: UUID, evidence_id: UUID
    ) -> EvidenceItem | None: ...
```

Every public repository method requires tenant scope except bounded Watchdog scans, which return
opaque IDs and tenant IDs but no source/Evidence text. Old `CaseAttachmentRepository` and
`CitationRepository` become legacy read-only adapters.

`complete_after_verification()` treats `verification_ref` as the authoritative
`source_index_manifests.manifest_id`. Its conditional completion verifies that the manifest belongs
to the same tenant/source/version/physical collection/configuration and proves complete Strong
readback and source reconciliation; the reference must never be ignored or replaced by a Worker
assertion.

- [ ] **Step 1: Write failing repository race and scope tests**

```python
async def test_only_one_worker_claims_pending_search_job(pg_session_factory) -> None:
    first, second = await asyncio.gather(
        claim_with_worker("worker-a"),
        claim_with_worker("worker-b"),
    )
    claimed = [x for x in (first, second) if isinstance(x, ClaimedSearchIndexJob)]
    rejected = [x for x in (first, second) if isinstance(x, JobClaimRejected)]
    assert len(claimed) == 1
    assert len(rejected) == 1
    assert rejected[0].reason == "lease_held"


async def test_stale_lease_owner_cannot_complete_job() -> None:
    claimed_a = await claim("worker-a")
    claimed_b = await expire_and_reclaim(claimed_a, "worker-b")
    assert await complete(claimed_a) is None
    assert await complete(claimed_b) is not None


async def test_attachment_repository_never_returns_other_tenant() -> None:
    assert await repo.get_for_update(
        tenant_id=TENANT_B,
        case_id=CASE_A,
        attachment_id=ATTACHMENT_A,
    ) is None
```

Cover `FOR UPDATE` budget locking, duplicate client request, `SKIP LOCKED` Watchdog scans,
append-only persistence, immutable safety findings/quarantine reviews, no raw content in Watchdog
projections, and relation ownership.

- [ ] **Step 2: Run repository tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/attachments/test_attachment_repositories.py apps/api/tests/evidence/test_evidence_repositories.py apps/api/tests/search_index/test_search_index_repositories.py -q
```

Expected: FAIL because the models and repositories do not exist.

- [ ] **Step 3: Implement explicit ORM mappings and scoped repositories**

Map every migration column explicitly. Configure security-sensitive relationships with
`lazy="raise"`. Claim methods use one conditional `UPDATE ... RETURNING`; after a zero-row result,
perform a tenant-safe status-only read to classify `already_completed`, `lease_held`,
`not_dispatchable`, or `not_found`.

- [ ] **Step 4: Verify persistence behavior**

Run:

```powershell
python -m pytest apps/api/tests/attachments/test_attachment_repositories.py apps/api/tests/evidence/test_evidence_repositories.py apps/api/tests/search_index/test_search_index_repositories.py -q
python -m ruff check apps/api/app/models apps/api/app/repositories apps/api/tests/attachments apps/api/tests/evidence apps/api/tests/search_index
python -m mypy apps/api/app/models apps/api/app/repositories
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/models aus-finops-ai-copilot/apps/api/app/repositories aus-finops-ai-copilot/apps/api/tests/attachments aus-finops-ai-copilot/apps/api/tests/evidence aus-finops-ai-copilot/apps/api/tests/search_index
git commit -m "feat: persist attachment evidence and index state"
```

### Task 4: Stream uploads into opaque quarantine storage and enforce admission limits

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/attachment_admission_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/attachment_object_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/document_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/storage/s3_client.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/attachments/test_attachment_admission_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/attachments/test_attachment_object_service.py`

The storage key is server-generated:

```text
quarantine/{tenant_uuid}/{case_uuid}/{attachment_uuid}/{source_version_uuid}/original
safe/{tenant_uuid}/{case_uuid}/{attachment_uuid}/{source_version_uuid}/document.pdf
```

The original filename is encrypted PostgreSQL metadata, never part of a bucket key, log line,
metric label, or Celery payload. `AttachmentObjectService` exposes bounded streaming methods and
never returns a public bucket URL.

- [ ] **Step 1: Write failing streaming, scope, and hard-limit tests**

Test zero-byte input, a body that exceeds 20,000,000 bytes mid-stream, ten versus eleven active
attachments, 100,000,000 aggregate active bytes, a tenant lowering a platform limit, a tenant
attempting to raise a platform limit, duplicate `client_request_id`, a Case in another tenant, and
cleanup of an incomplete quarantine object. Prove that the API never calls `UploadFile.read()` with
an unbounded size.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/attachments/test_attachment_admission_service.py apps/api/tests/attachments/test_attachment_object_service.py -q
```

Expected: FAIL because the services do not exist.

- [ ] **Step 3: Implement streaming admission**

`AttachmentAdmissionService.begin_upload()` authorizes `attachment.upload`, locks the Case
attachment budget row, calculates effective limits with `min(platform, tenant_override)`, reserves
one slot and the declared byte budget, and creates an idempotency record. Stream fixed-size blocks
while calculating SHA-256 and actual bytes. If the actual byte count differs from the reservation,
reconcile it under the same Case budget lock.

After the opaque object is durable, one PostgreSQL transaction creates the attachment,
`source_version` as the pending version, `attachment_processing_job`,
`attachment.processing.requested` Outbox row, and audit event. A new attachment has no current
version until reconciliation; a replacement keeps the old current version usable while the pending
version is processed. A failed database transaction leaves an orphan marker for an object-storage
janitor; it must not make the attachment active. Duplicate requests return the previously created
resource.

- [ ] **Step 4: Verify upload admission behavior**

Run:

```powershell
python -m pytest apps/api/tests/attachments/test_attachment_admission_service.py apps/api/tests/attachments/test_attachment_object_service.py -q
python -m ruff check apps/api/app/services/attachment_admission_service.py apps/api/app/services/attachment_object_service.py apps/api/tests/attachments
python -m mypy apps/api/app/services/attachment_admission_service.py apps/api/app/services/attachment_object_service.py
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services aus-finops-ai-copilot/apps/api/app/storage/s3_client.py aus-finops-ai-copilot/apps/api/tests/attachments
git commit -m "feat: add bounded attachment upload admission"
```

### Task 5: Add the real development file-safety and OCR runtime

**Files:**
- Create: `aus-finops-ai-copilot/packages/file_safety/__init__.py`
- Create: `aus-finops-ai-copilot/packages/file_safety/contracts.py`
- Create: `aus-finops-ai-copilot/packages/file_safety/signature.py`
- Create: `aus-finops-ai-copilot/packages/file_safety/clamav_client.py`
- Create: `aus-finops-ai-copilot/packages/file_safety/sanitizer_client.py`
- Create: `aus-finops-ai-copilot/packages/file_safety/ocr_client.py`
- Create: `aus-finops-ai-copilot/services/document-sanitizer/Dockerfile`
- Create: `aus-finops-ai-copilot/services/document-sanitizer/entrypoint.py`
- Create: `aus-finops-ai-copilot/services/document-sanitizer/requirements.lock`
- Modify: `aus-finops-ai-copilot/docker-compose.yml`
- Modify: `aus-finops-ai-copilot/.env.example`
- Create: `aus-finops-ai-copilot/tests/file_safety/test_signature.py`
- Create: `aus-finops-ai-copilot/tests/file_safety/test_file_safety_clients.py`
- Create: `aus-finops-ai-copilot/tests/file_safety/fixtures/README.md`

The sanitizer container has a read-only root filesystem, dropped Linux capabilities, resource
limits, a temporary writable volume, and no external network. It accepts a local object reference,
converts supported documents in isolation, rasterizes every page, and rebuilds a standard PDF.
ClamAV runs as `clamd` on an internal-only network. OCR uses Tesseract/OCRmyPDF and returns one
page-level quality record per sanitized PDF page. No deterministic production threshold is introduced here.
The integration tests invoke the sanitizer through `docker exec` and its container-local
`127.0.0.1:8080`; the internal-only network deliberately has no host port publishing. They do not
weaken the network boundary by using a host-loopback endpoint.

- [ ] **Step 1: Add safe non-malicious test fixtures and fixture-generation instructions**

Commit only synthetic fixtures. Do not commit live malware. Use an EICAR fixture generated during
the test run and ensure antivirus tests are restricted to the isolated development profile.

- [ ] **Step 2: Write failing contract and failure-mode tests**

Cover PDF/DOCX/TXT/JPG/PNG magic signatures, `.doc` rejection, extension/MIME/signature mismatch,
password-protected input, macro/embedded-object detection, ClamAV unhealthy, sanitizer unhealthy,
OCR unhealthy, sanitizer timeout, sanitized PDF page output, and page-level OCR metadata.
Classify malware and deterministic active content as `HARD_REJECT`; classify instruction-like text
that may itself be business evidence as `HUMAN_REVIEWABLE`.

- [ ] **Step 3: Implement clients and the isolated sanitizer**

All clients use bounded timeouts and typed errors. A dependency health failure returns a terminal or
retryable domain failure according to versioned policy; no adapter returns a successful placeholder.
The sanitizer output includes input/output SHA-256, detected type, page count, removed-feature
findings, tool versions, and a signed processing manifest.
The sanitizer never resolves external links, remote images, templates, fonts, or document
references; such references are recorded as findings and removed from the safe PDF.

- [ ] **Step 4: Verify service isolation and real-tool integration**

Run:

```powershell
docker compose --profile file-safety config
docker compose --profile file-safety up -d clamav document-sanitizer
python -m pytest tests/file_safety -q -m "not live_malware"
python -m pytest tests/file_safety -q -m file_safety_integration
$sanitizerContainerId = docker compose --profile file-safety ps -q document-sanitizer
docker inspect $sanitizerContainerId --format '{{json .HostConfig.CapDrop}} {{json .HostConfig.ReadonlyRootfs}} {{json .NetworkSettings.Networks}}'
```

Expected: tests exit 0; inspection shows dropped capabilities, read-only root, and only the internal
document-processing network. If the local platform cannot enforce an isolation control, stop and
record a compatibility blocker instead of weakening fail-closed behavior.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/packages/file_safety aus-finops-ai-copilot/services/document-sanitizer aus-finops-ai-copilot/docker-compose.yml aus-finops-ai-copilot/.env.example aus-finops-ai-copilot/tests/file_safety
git commit -m "feat: add isolated attachment safety pipeline"
```

### Task 6: Implement durable attachment-processing dispatch, leases, and recovery

**Files:**
- Create: `aus-finops-ai-copilot/apps/worker/worker/tasks/attachment_processing.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/services/processing_job_runner.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/services/processing_watchdog.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/celery_app.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/dispatchers/outbox_dispatcher.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/test_attachment_processing_dispatch.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/test_processing_job_lease.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/test_processing_watchdog.py`

Dispatcher payload:

```json
{"processing_job_id": "uuid"}
```

It contains no tenant, Case, object key, filename, or processing instructions. The Worker reloads
all trusted scope and stage data from PostgreSQL.

- [ ] **Step 1: Write failing delivery, duplicate, lease, heartbeat, crash, and cancellation tests**

Prove duplicate Outbox dispatch does not create a second job; two Workers cannot both claim; a
valid owner can heartbeat; a stale owner/token/version cannot update or finish; Watchdog requeues
only expired retryable work; a cancellation prevents the next stage; and Celery result state is not
consulted as business truth.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/worker/tests/test_attachment_processing_dispatch.py apps/worker/tests/test_processing_job_lease.py apps/worker/tests/test_processing_watchdog.py -q
```

Expected: FAIL because the task and job runner do not exist.

- [ ] **Step 3: Implement the bounded task lifecycle**

Configure `acks_late=True` and reject-on-worker-lost for this task. `ProcessingJobRunner` performs a
single conditional claim, starts a periodic heartbeat, checks cancellation between stages, records
append-only attempts, and uses CAS completion. Retry counts and timing come only from versioned
configuration. Watchdog emits a new Outbox event after atomically moving an expired job to
`retry_pending`; it does not call Celery directly.

- [ ] **Step 4: Verify recovery semantics**

Run:

```powershell
python -m pytest apps/worker/tests/test_attachment_processing_dispatch.py apps/worker/tests/test_processing_job_lease.py apps/worker/tests/test_processing_watchdog.py -q
python -m ruff check apps/worker/worker/tasks/attachment_processing.py apps/worker/worker/services apps/worker/tests
python -m mypy apps/worker/worker/tasks/attachment_processing.py apps/worker/worker/services
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/worker/worker aus-finops-ai-copilot/apps/worker/tests
git commit -m "feat: add recoverable attachment processing jobs"
```

### Task 7: Build canonical safe pages, OCR quality, and page-limit activation

**Files:**
- Create: `aus-finops-ai-copilot/packages/ingestion/safe_document_parser.py`
- Create: `aus-finops-ai-copilot/packages/ingestion/page_models.py`
- Create: `aus-finops-ai-copilot/packages/ingestion/untrusted_content.py`
- Modify: `aus-finops-ai-copilot/packages/ingestion/parsers.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/services/processing_job_runner.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/attachment_quarantine_service.py`
- Create: `aus-finops-ai-copilot/tests/ingestion/test_safe_document_parser.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/test_attachment_page_activation.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/attachments/test_attachment_quarantine_service.py`

`CanonicalPage` preserves sanitized PDF page number, text structure, title/paragraph/table/cell
locators, detected language, and source hashes. Each page has exactly one page-level OCR quality
record: `quality`, optional diagnostic/evaluation-only `score`, OCR engine/version,
preprocessing/config version, and processing time or manifest reference. It does not persist OCR
blocks or per-word, per-block, or per-cell confidence. Suspicious document instructions become
untrusted-content findings; they never change permissions or tool behavior.

- [ ] **Step 1: Write failing parser, locator, OCR-quality, and page-budget tests**

Test multi-page PDF, DOCX converted to PDF, paginated TXT, one-page JPG/PNG, scanned pages, tables,
blank pages, mixed page-level OCR quality, suspicious instruction text, 300 versus 301 aggregate active
pages, and two concurrent attachments whose combined result crosses the cap. Test that malware and
deterministic threats cannot request release; suspicious instruction content is quarantined;
the uploader/requester cannot approve; a different authorized reviewer can complete the Plan 01
four-eyes flow; denial remains quarantined; and approval restarts at `scanning` with a new attempt.
Assert exactly one immutable page-quality record per sanitized PDF page and that no word/block/cell
confidence is persisted. Assert its optional score is not usable as a business fact truth value.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest tests/ingestion/test_safe_document_parser.py apps/worker/tests/test_attachment_page_activation.py apps/api/tests/attachments/test_attachment_quarantine_service.py -q
```

Expected: FAIL because canonical page types and atomic activation do not exist.

- [ ] **Step 3: Implement parsing and atomic page admission**

Parse only the sanitized PDF. Store page structure and title/paragraph/table/cell provenance plus
one page-level OCR quality record; do not normalize away
amounts, dates, negation, headings, or table relationships. After actual page count is known, lock
the Case attachment budget and conditionally activate the new source membership. If the effective
page cap is exceeded, mark only the new attachment `rejected_limit`, release its reserved active
file/byte budget in the same transaction, retain its audit/processing metadata and controlled
object reference, enqueue no index jobs, and leave existing attachments unchanged.

OCR and suspicious-content classifications consume an explicit versioned evaluation config. If no
approved config exists, persist the extraction result but fail the readiness gate safely.

`AttachmentQuarantineService` consumes Plan 01 `FourEyesApprovalService`. It accepts a release
request only for a `HUMAN_REVIEWABLE` finding, derives requester/reviewer identity from
`AuthorizedActor`, requires exact sanitized-preview view proof and a signed reason, and prevents
the uploader/requester from approving. Approval appends a review record and a new processing
attempt/Outbox event that starts at `scanning`; it never edits or suppresses the finding.
If the rerun completes, the unresolved safety provenance remains visible and forces at least
`ready_with_warning`; it cannot silently become a clean `ready`.

- [ ] **Step 4: Verify canonical parsing and races**

Run:

```powershell
python -m pytest tests/ingestion/test_safe_document_parser.py apps/worker/tests/test_attachment_page_activation.py apps/api/tests/attachments/test_attachment_quarantine_service.py -q
python -m ruff check packages/ingestion apps/worker/tests/test_attachment_page_activation.py apps/api/app/services/attachment_quarantine_service.py apps/api/tests/attachments/test_attachment_quarantine_service.py
python -m mypy packages/ingestion apps/api/app/services/attachment_quarantine_service.py
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/packages/ingestion aus-finops-ai-copilot/apps/worker/worker/services/processing_job_runner.py aus-finops-ai-copilot/apps/api/app/services/attachment_quarantine_service.py aus-finops-ai-copilot/tests/ingestion aus-finops-ai-copilot/apps/worker/tests/test_attachment_page_activation.py aus-finops-ai-copilot/apps/api/tests/attachments/test_attachment_quarantine_service.py
git commit -m "feat: parse canonical safe attachment pages"
```

### Task 8: Replace flat chunks with authoritative Parent/Child source records

**Files:**
- Create: `aus-finops-ai-copilot/packages/ingestion/parent_child_chunker.py`
- Create: `aus-finops-ai-copilot/packages/ingestion/chunk_config.py`
- Modify: `aus-finops-ai-copilot/packages/ingestion/chunker.py`
- Create: `aus-finops-ai-copilot/tests/ingestion/test_parent_child_chunker.py`

The chunker accepts an explicit immutable `ChunkingConfig` containing tokenizer identity, parent and
child sizes, overlap, boundary policy, and config version. No default values are allowed. Parent
text supplies reconstruction context; searchable Child text supplies the retrieval projection.

- [ ] **Step 1: Write failing structure and determinism tests**

Cover headings, paragraphs, tables, lists, page boundaries, empty pages, oversized
tables, stable IDs under retry, changed IDs when source content or config changes, no overlap across
unrelated sections, exact locator containment, reconstruction of a Child's Parent, and inheritance
of each Child/Parent `extraction_quality` from its source page.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest tests/ingestion/test_parent_child_chunker.py -q
```

Expected: FAIL because the new chunker does not exist.

- [ ] **Step 3: Implement the explicit structure-aware chunker**

Use deterministic UUIDv5 IDs over tenant, source version, structure path, ordinal, content hash, and
chunk-config version. Canonical and search text are stored in PostgreSQL; neither embedding nor
Milvus is called here. Disable the old `800/100` defaults and reject execution without a validated,
versioned configuration.

- [ ] **Step 4: Verify chunk behavior**

Run:

```powershell
python -m pytest tests/ingestion/test_parent_child_chunker.py -q
python -m ruff check packages/ingestion tests/ingestion/test_parent_child_chunker.py
python -m mypy packages/ingestion/parent_child_chunker.py packages/ingestion/chunk_config.py
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/packages/ingestion aus-finops-ai-copilot/tests/ingestion/test_parent_child_chunker.py
git commit -m "feat: add authoritative parent child chunks"
```

### Task 9: Atomically create authoritative chunks, index jobs, and Outbox delivery

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/source_index_planning_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/search_index_job_repository.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/services/processing_job_runner.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/search_index/test_source_index_planning_service.py`

For source version `S` with searchable Children `C1..Cn`, one transaction creates:

```text
n UPSERT_CHUNK jobs with idempotency keys:
  attachment:{S}:chunk:{Ci}:projection:{projection_config_version}

1 RECONCILE_SOURCE job with idempotency key:
  attachment:{S}:reconcile:{manifest_hash}:projection:{projection_config_version}

n+1 Outbox rows that contain only the durable job IDs
```

- [ ] **Step 1: Write failing atomicity and idempotency tests**

Test complete transaction success, rollback after Parent/Child insertion, rollback after Job
insertion, duplicate processing delivery, changed projection config, reconcile dependencies, and
zero-searchable-Child input. Prove a committed authoritative Child can never lack its required Job
and Outbox row.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/search_index/test_source_index_planning_service.py -q
```

Expected: FAIL because the planning service does not exist.

- [ ] **Step 3: Implement one transaction boundary**

Build and hash a source manifest containing ordered Child IDs, source version, sanitized content
hash, chunk-config version, and projection-config version. Insert immutable pages, Parents,
Children, Jobs, Job dependencies, and Outbox rows in one SQLAlchemy transaction. Unique
idempotency constraints convert duplicate delivery into a read of the existing work set.

- [ ] **Step 4: Verify the transaction**

Run:

```powershell
python -m pytest apps/api/tests/search_index/test_source_index_planning_service.py -q
python -m ruff check apps/api/app/services/source_index_planning_service.py apps/api/tests/search_index
python -m mypy apps/api/app/services/source_index_planning_service.py
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/source_index_planning_service.py aus-finops-ai-copilot/apps/api/app/repositories/search_index_job_repository.py aus-finops-ai-copilot/apps/worker/worker/services/processing_job_runner.py aus-finops-ai-copilot/apps/api/tests/search_index
git commit -m "feat: atomically plan attachment index work"
```

### Task 10: Define the managed `case_attachment_chunks` Milvus schema

**Files:**
- Create: `aus-finops-ai-copilot/packages/retrieval/milvus/schemas.py`
- Create: `aus-finops-ai-copilot/packages/retrieval/milvus/entity_ids.py`
- Create: `aus-finops-ai-copilot/packages/retrieval/milvus/collection_manager.py`
- Create: `aus-finops-ai-copilot/tests/retrieval/milvus/test_attachment_schema.py`
- Create: `aus-finops-ai-copilot/tests/retrieval/milvus/test_collection_manager.py`

The versioned physical Collection template has dynamic fields disabled and includes only the
rebuildable retrieval projection:

```text
entity_id                  VARCHAR primary key
tenant_id                  VARCHAR
case_id                    VARCHAR
attachment_id              VARCHAR
source_version_id          VARCHAR
child_chunk_id             VARCHAR
parent_chunk_id            VARCHAR
content_hash               VARCHAR
canonical_version          VARCHAR
chunk_config_version       VARCHAR
projection_config_version  VARCHAR
index_visibility           VARCHAR
page_start                 INT64
page_end                   INT64
search_text                VARCHAR
dense_vector               FLOAT_VECTOR
bm25_sparse_vector         SPARSE_FLOAT_VECTOR
```

`tenant_id` is the Milvus Partition Key and `case_id` is required for every entity. The physical
name is versioned; `case_attachment_chunks` is the stable logical Alias. Exact dense
dimension, every `VARCHAR` maximum length, analyzer/BM25 configuration, HNSW parameters, and active
physical version are mandatory inputs from evaluated configuration, never module defaults.

- [ ] **Step 1: Write failing schema and identity tests**

Assert dynamic fields are disabled, required scalar filter fields exist, primary keys are
deterministic, `tenant_id` is the Partition Key, `case_id` is non-nullable, source/config/hash
changes produce new entity IDs, unknown fields are rejected, and the Collection cannot be created
without explicit evaluated vector dimension and index settings.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest tests/retrieval/milvus/test_attachment_schema.py tests/retrieval/milvus/test_collection_manager.py -q
```

Expected: FAIL because Milvus schema support does not exist.

- [ ] **Step 3: Implement schema creation without activating an Alias**

`CollectionManager.create_version()` may create a named test or candidate Collection and its Dense
HNSW and built-in BM25 Sparse functions. It may not switch the stable Alias. Plan 04 owns retrieval
evaluation and Alias activation. Integration tests use an explicit small test dimension only and
label it as test configuration. Collection creation uses `svc_milvus_collection_admin`; the Milvus
Worker's `svc_milvus_worker` credential is never accepted by this component.

- [ ] **Step 4: Verify against the development Milvus instance**

Run:

```powershell
docker compose --profile milvus up -d
python -m pytest tests/retrieval/milvus/test_attachment_schema.py tests/retrieval/milvus/test_collection_manager.py -q -m "unit or milvus_integration"
python -m ruff check packages/retrieval/milvus tests/retrieval/milvus
python -m mypy packages/retrieval/milvus
```

Expected: all commands exit 0; the test Collection has no dynamic field and no production/development
stable Alias is changed.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/packages/retrieval/milvus aus-finops-ai-copilot/tests/retrieval/milvus
git commit -m "feat: define managed attachment milvus schema"
```

### Task 11: Implement the dedicated Milvus Worker

**Files:**
- Create: `aus-finops-ai-copilot/apps/milvus_worker/__init__.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/celery_app.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/tasks.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/job_runner.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/projection_builder.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/strong_verifier.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/watchdog.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/dispatchers/outbox_dispatcher.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/tests/test_job_runner.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/tests/test_strong_verifier.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/tests/test_worker_permissions.py`

The Celery task accepts only:

```python
def process_search_index_job(job_id: str) -> None: ...
```

The Milvus Worker claims the row first. Only a successful `UPDATE ... WHERE status IN
('pending', 'retry_pending') ... RETURNING *` result may proceed. A zero-row result exits without a
Milvus write after classifying the current state.

- [ ] **Step 1: Write failing claim-to-write and permission tests**

Cover duplicate Celery delivery, two concurrent Workers, failed claim, stale lease, heartbeat,
crash before upsert, crash after upsert, crash after Strong readback, cancellation, embedding
failure, Milvus failure, database completion failure, and a stale Worker trying to finalize.
Assert the service account cannot Search, alter schemas, switch Aliases, or access unmanaged
Collections.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/milvus_worker/tests -q
```

Expected: FAIL because the Worker does not exist.

- [ ] **Step 3: Implement authoritative loading and deterministic upsert**

After claim, load the job, source, and Child from PostgreSQL by trusted IDs and verify tenant,
Case, active source version, status, content hash, and projection config. Build `search_text` and
embedding through an explicitly configured provider. Use deterministic `entity_id` and Milvus
upsert with `index_visibility=staged`. A pending replacement version is valid work even though it
is not yet the PostgreSQL current version; it must match the attachment's exact pending version.
Never copy Milvus scalar/text fields back into PostgreSQL truth.

Use a lease token and monotonically increasing job version. Heartbeat renews only the matching
owner/token/version. Each attempt records tool/config versions and outcome without raw source text.

- [ ] **Step 4: Implement Strong primary-key readback before completion**

Query by exact `entity_id` with Strong consistency—not vector Search—and verify every expected
identity, scope, status, version, hash, page locator, search-text hash, and vector/config reference.
Persist a verification record, then CAS-complete the Job. A mismatch is retryable only according to
the bounded policy and never marks the attachment ready.

- [ ] **Step 5: Verify Worker behavior**

Run:

```powershell
python -m pytest apps/milvus_worker/tests -q
python -m ruff check apps/milvus_worker apps/worker/worker/dispatchers/outbox_dispatcher.py
python -m mypy apps/milvus_worker
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/milvus_worker aus-finops-ai-copilot/apps/worker/worker/dispatchers/outbox_dispatcher.py
git commit -m "feat: add leased milvus indexing worker"
```

### Task 12: Reconcile every source and publish attachment readiness

**Files:**
- Create: `aus-finops-ai-copilot/apps/milvus_worker/source_reconciler.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/attachment_readiness_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/case_run_precondition_service.py`
- Create: `aus-finops-ai-copilot/apps/milvus_worker/tests/test_source_reconciler.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/attachments/test_attachment_readiness_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runs/test_attachment_preconditions.py`

`RECONCILE_SOURCE` is claimable only after every expected `UPSERT_CHUNK` dependency is completed.
It Strong-reads the exact manifest entity IDs through the Worker's key-only Query provider and
verifies the expected staged count, source version, ordered identities, hashes, and configurations.

- [ ] **Step 1: Write failing completeness, stale-candidate, and readiness tests**

Cover missing Child, duplicate entity identity, wrong tenant/Case/source/hash/config, stale source
version, incomplete Job, transient Milvus outage, permanent index failure, all-ready Case,
`ready_with_warning`, no attachments, processing attachment,
legacy-only attachment, quarantined attachment, and a newly rejected over-page attachment that was
never activated.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/milvus_worker/tests/test_source_reconciler.py apps/api/tests/attachments/test_attachment_readiness_service.py apps/api/tests/runs/test_attachment_preconditions.py -q
```

Expected: FAIL because reconciliation and readiness services do not exist.

- [ ] **Step 3: Implement manifest reconciliation and readiness CAS**

Store the expected and observed manifest hashes, counts, verified entity IDs, Strong consistency
proof, Milvus physical Collection version, and verification time. The Milvus Worker then upserts the
exact manifest entities from `staged` to `searchable` and Strong-reads the same IDs again. It has no
arbitrary scalar Query or vector Search method.

After searchable verification, invoke `AttachmentReadinessService`. It reloads PostgreSQL truth and
in one CAS transaction promotes the exact pending source version to current, marks its source
version `ready` or `ready_with_warning`, clears the pending pointer, and supersedes the previous
current version when present. The old current version remains usable until this transaction. An old
reconciliation can never activate a superseded or no-longer-pending source.

`CaseRunPreconditionService` returns deterministic machine-readable blockers for any active
attachment that is not ready, any missing approved parsing/index configuration, or unhealthy
required retrieval infrastructure. It never relies on front-end button state.

- [ ] **Step 4: Verify fail-closed readiness**

Run:

```powershell
python -m pytest apps/milvus_worker/tests/test_source_reconciler.py apps/api/tests/attachments/test_attachment_readiness_service.py apps/api/tests/runs/test_attachment_preconditions.py -q
python -m ruff check apps/milvus_worker/source_reconciler.py apps/api/app/services/attachment_readiness_service.py apps/api/app/services/case_run_precondition_service.py
python -m mypy apps/milvus_worker/source_reconciler.py apps/api/app/services/attachment_readiness_service.py apps/api/app/services/case_run_precondition_service.py
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/milvus_worker/source_reconciler.py aus-finops-ai-copilot/apps/api/app/services/attachment_readiness_service.py aus-finops-ai-copilot/apps/api/app/services/case_run_precondition_service.py aus-finops-ai-copilot/apps/milvus_worker/tests/test_source_reconciler.py aus-finops-ai-copilot/apps/api/tests/attachments/test_attachment_readiness_service.py aus-finops-ai-copilot/apps/api/tests/runs/test_attachment_preconditions.py
git commit -m "feat: gate runs on reconciled attachment readiness"
```

### Task 13: Implement the Evidence Ledger write authority

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/evidence_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/evidence_policy.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/evidence_proposal_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/evidence_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/evidence/test_evidence_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/evidence/test_evidence_proposals.py`

Only `EvidenceService` may append/supersede Evidence Sources, Items, Relations, and status events.
Agent output is an `EvidenceChangeSet` proposal; it does not contain trusted tenant/Case/actor,
cannot set `verified`, and cannot select a more authoritative source role.

- [ ] **Step 1: Write failing authority, scope, provenance, and idempotency tests**

Cover cross-tenant denial, wrong Case, direct repository use rejected outside the service unit of
work, model-supplied tenant/role ignored, source locator ownership, duplicate proposal operation,
unsupported source, invalid lifecycle transition, withdrawn/superseded source, and Agent attempt to
self-verify. Prove identical repeated delivery creates no duplicate Evidence entity.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/evidence/test_evidence_service.py apps/api/tests/evidence/test_evidence_proposals.py -q
```

Expected: FAIL because Evidence services do not exist.

- [ ] **Step 3: Implement proposal validation and append-only application**

The service receives Plan 01 `AuthorizedActor` and trusted Run scope, derives source role from the
PostgreSQL source, validates locator and hash against the current immutable source version, applies
the Evidence state machine, and writes Evidence events plus Audit in one transaction. Use the
Plan 02 operation/idempotency mechanism keyed by Run, node, proposal ID, and source version.

Facts originating from `low_confidence_ocr` are marked with that quality and cannot become the sole
verified support of a high-materiality claim. Document Prompt Injection findings are preserved as
safety metadata, never executed.

- [ ] **Step 4: Verify Evidence authority**

Run:

```powershell
python -m pytest apps/api/tests/evidence/test_evidence_service.py apps/api/tests/evidence/test_evidence_proposals.py -q
python -m ruff check apps/api/app/services/evidence_service.py apps/api/app/services/evidence_policy.py apps/api/app/services/evidence_proposal_service.py apps/api/tests/evidence
python -m mypy apps/api/app/services/evidence_service.py apps/api/app/services/evidence_policy.py apps/api/app/services/evidence_proposal_service.py
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/evidence_service.py aus-finops-ai-copilot/apps/api/app/services/evidence_policy.py aus-finops-ai-copilot/apps/api/app/services/evidence_proposal_service.py aus-finops-ai-copilot/apps/api/app/repositories/evidence_repository.py aus-finops-ai-copilot/apps/api/tests/evidence
git commit -m "feat: add evidence ledger write authority"
```

### Task 14: Preserve conflicts, supersession, and independent Human Attestation

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/services/evidence_conflict_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/human_attestation_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/evidence/test_evidence_conflicts.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/evidence/test_human_attestation.py`

- [ ] **Step 1: Write failing conflict and attestation tests**

Test contradictory amounts/dates/actors, two sources with different authority, a corrected
attachment version, withdrawal, attestation by the original assertion author, attestation by an
unauthorized role, attestation without viewing the exact source version, repeated attestation,
low-confidence OCR as sole support for a high-materiality fact, and attempts to overwrite or
hard-delete the disputed record.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/evidence/test_evidence_conflicts.py apps/api/tests/evidence/test_human_attestation.py -q
```

Expected: FAIL because conflict and attestation services do not exist.

- [ ] **Step 3: Implement append/relation/supersede behavior**

Contradictory facts coexist and receive an explicit `conflicts_with` relation plus `disputed`
status. A corrected source creates new Evidence and `supersedes` relations; it does not edit old
content. Withdrawal ends active use while retaining provenance and impact records.

Human Attestation requires an independent authorized senior human Reviewer, exact source-version
view proof, the external system category and reference, an explicit signed statement and reason.
The original Case Handler/assertion author cannot self-verify. Agent, Worker, Service Account, and
the original automated extractor cannot attest. Attestation adds support; it does not erase OCR
quality or automatically resolve a conflict.

- [ ] **Step 4: Verify ledger history**

Run:

```powershell
python -m pytest apps/api/tests/evidence/test_evidence_conflicts.py apps/api/tests/evidence/test_human_attestation.py -q
python -m ruff check apps/api/app/services/evidence_conflict_service.py apps/api/app/services/human_attestation_service.py apps/api/tests/evidence
python -m mypy apps/api/app/services/evidence_conflict_service.py apps/api/app/services/human_attestation_service.py
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/evidence_conflict_service.py aus-finops-ai-copilot/apps/api/app/services/human_attestation_service.py aus-finops-ai-copilot/apps/api/tests/evidence
git commit -m "feat: preserve evidence conflicts and attestations"
```

### Task 15: Preserve the unavailable `StructuredDataProvider` extension boundary

**Files:**
- Create: `aus-finops-ai-copilot/packages/integrations/structured_data.py`
- Create: `aus-finops-ai-copilot/apps/api/app/integrations/unavailable_structured_data.py`
- Create: `aus-finops-ai-copilot/tests/integrations/test_structured_data_provider.py`

```python
class StructuredDataProvider(Protocol):
    async def get_case_records(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        request: StructuredDataRequest,
    ) -> StructuredDataResult: ...


class StructuredDataStatus(StrEnum):
    AVAILABLE = "available"
    NOT_CONFIGURED = "not_configured"
```

- [ ] **Step 1: Write a failing no-fake-provider test**

Assert the default adapter returns typed `NOT_CONFIGURED`, no empty-success result, no invented
records, and no outbound connection. Assert callers cannot turn `NOT_CONFIGURED` into Evidence.

- [ ] **Step 2: Run the test to verify failure**

Run:

```powershell
python -m pytest tests/integrations/test_structured_data_provider.py -q
```

Expected: FAIL because the interface does not exist.

- [ ] **Step 3: Implement the protocol and explicit unavailable adapter**

Register only `UnavailableStructuredDataProvider` in development. Include a stable reason code for
Run planning and user-visible status. Do not add CRM, transaction, payment, mock, or fixture-backed
runtime adapters.

- [ ] **Step 4: Verify the boundary**

Run:

```powershell
python -m pytest tests/integrations/test_structured_data_provider.py -q
python -m ruff check packages/integrations apps/api/app/integrations tests/integrations
python -m mypy packages/integrations/structured_data.py apps/api/app/integrations/unavailable_structured_data.py
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/packages/integrations aus-finops-ai-copilot/apps/api/app/integrations aus-finops-ai-copilot/tests/integrations
git commit -m "feat: expose unavailable structured data boundary"
```

### Task 16: Expose authorized attachment, readiness, Evidence, and reprocessing APIs

**Files:**
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/documents.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/evidence.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/runs.py`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/attachments.py`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/evidence.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/case_run_precondition_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_attachment_routes.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_evidence_routes.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/api/test_run_attachment_gate.py`
- Create: `aus-finops-ai-copilot/scripts/export_openapi.py`
- Create: `aus-finops-ai-copilot/scripts/check_openapi_breaking.py`
- Create: `aus-finops-ai-copilot/tests/tooling/test_openapi_tools.py`
- Create: `aus-finops-ai-copilot/docs/api/openapi-plan02.json`
- Create: `aus-finops-ai-copilot/docs/api/openapi-plan03.json`

Required endpoints:

```text
POST /cases/{case_id}/attachments
GET  /cases/{case_id}/attachments
GET  /cases/{case_id}/attachments/{attachment_id}/status
GET  /cases/{case_id}/attachments/{attachment_id}/content
POST /cases/{case_id}/attachments/{attachment_id}/reprocess
POST /cases/{case_id}/attachments/{attachment_id}/quarantine-release-requests
GET  /cases/{case_id}/evidence
GET  /cases/{case_id}/evidence/{evidence_id}
POST /cases/{case_id}/evidence/{evidence_id}/attestations
```

`content` returns a short-lived application-mediated safe-document response only after
authorization; it never discloses the bucket/key or original quarantine object.

- [ ] **Step 1: Write failing API authorization and state tests**

Cover every endpoint across tenant, Case, role, lifecycle, and Plan 02 active-Turn mutation lock.
Test upload limits, idempotency header, readiness status, original-object download denial,
legacy-reference reprocessing, repeated reprocessing, reprocess while active, superseded source,
hard-reject release denial, reviewable quarantine release request, same-user four-eyes denial,
Evidence filtering, attestation, and machine-readable Run blockers.

- [ ] **Step 2: Add and test deterministic OpenAPI snapshot tools**

Before changing the routes, add tools that export sorted canonical JSON and report removed paths,
methods, request fields, response fields, and changed requiredness. Test them with synthetic
schemas, then export the implemented Plan 02 API as `docs/api/openapi-plan02.json`.

Run:

```powershell
python -m pytest tests/tooling/test_openapi_tools.py -q
python scripts/export_openapi.py --output docs/api/openapi-plan02.json
```

Expected: tests exit 0 and the baseline is deterministic across two exports.

- [ ] **Step 3: Run API tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/api/test_attachment_routes.py apps/api/tests/api/test_evidence_routes.py apps/api/tests/api/test_run_attachment_gate.py -q
```

Expected: FAIL because the new routes and gates do not exist.

- [ ] **Step 4: Implement thin routes over domain services**

Routes receive `AuthorizedActor`, call resource-scoped authorization, and pass no model-selected
tenant. Upload is streamed. Reprocess requires `attachment.reprocess`, works only on
`legacy_reference` or explicitly retryable failed sources, creates a new immutable source version
and processing job, and never silently trusts old content.

Quarantine release uses `attachment.quarantine.request_release`; the existing Plan 01 approval API
and `AttachmentQuarantineService` perform independent approval. Malware and deterministic-threat
findings cannot enter that workflow. Successful approval requeues the exact source version at
`scanning`; the route cannot directly change attachment status.

Connect `CaseRunPreconditionService` to the Plan 02 Run-start mutation so both UI and API receive
the same blockers. Absence of attachments is allowed; presence of any active not-ready attachment
blocks. A rejected, never-activated new attachment does not break already ready attachments.

- [ ] **Step 5: Verify API behavior and schema**

Run:

```powershell
python -m pytest apps/api/tests/api/test_attachment_routes.py apps/api/tests/api/test_evidence_routes.py apps/api/tests/api/test_run_attachment_gate.py -q
python -m pytest tests/tooling/test_openapi_tools.py -q
python scripts/export_openapi.py --output docs/api/openapi-plan03.json
python scripts/check_openapi_breaking.py --baseline docs/api/openapi-plan02.json --candidate docs/api/openapi-plan03.json
python -m ruff check apps/api/app/routers apps/api/app/schemas apps/api/tests/api
python -m mypy apps/api/app/routers apps/api/app/schemas
```

Expected: tests, lint, and typing exit 0. The API diff must contain only the documented Plan 03
additions or explicit legacy deprecations; unexpected breaking changes stop the task.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/routers aus-finops-ai-copilot/apps/api/app/schemas aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/app/services/case_run_precondition_service.py aus-finops-ai-copilot/apps/api/tests/api aus-finops-ai-copilot/scripts/export_openapi.py aus-finops-ai-copilot/scripts/check_openapi_breaking.py aus-finops-ai-copilot/tests/tooling/test_openapi_tools.py aus-finops-ai-copilot/docs/api
git commit -m "feat: expose safe attachment and evidence APIs"
```

### Task 17: Evaluate Document/OCR Quality and Exercise the Full Attachment Path

**Files:**
- Create: `aus-finops-ai-copilot/packages/evaluation/documents/__init__.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/documents/contracts.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/documents/dataset.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/documents/metrics.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/documents/runner.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/documents/test_dataset.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/documents/test_metrics.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/documents/test_runner.py`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/document-ocr-v1/manifest.json`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/document-ocr-v1/pages.jsonl`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/document-ocr-v1/README.md`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/document-ocr-candidates.schema.json`
- Create: `aus-finops-ai-copilot/docs/evaluation/plan03-document-ocr-experiment.md`
- Create: `aus-finops-ai-copilot/tests/integration/test_attachment_evidence_pipeline.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_milvus_worker_recovery.py`
- Create: `aus-finops-ai-copilot/tests/security/test_attachment_tenant_isolation.py`
- Create: `aus-finops-ai-copilot/tests/security/test_document_prompt_injection.py`
- Create: `aus-finops-ai-copilot/tests/security/test_milvus_candidate_validation.py`
- Create: `aus-finops-ai-copilot/tests/e2e/test_attachment_readiness_run_gate.py`
- Create: `aus-finops-ai-copilot/scripts/fault_injection/plan03_crash_matrix.py`

**Interfaces:**

```python
from packages.evaluation.protocol.contracts import EvaluationArtifactRef, TrialSummary


class DocumentOcrEvaluationConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_id: str
    sanitizer_config_version: str
    ocr_engine_id: str
    ocr_engine_version: str
    ocr_preprocessing_config_version: str
    extraction_quality_policy_version: str
    suspicious_content_policy_version: str
    page_quality_score_candidates: tuple[float, ...]
    suspicious_score_threshold_candidates: tuple[float, ...]
    experiment_protocol_ref: EvaluationArtifactRef
    configuration_hash: str


class DocumentOcrEvaluationReport(BaseModel):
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

- Consumes: Plan 01 `ExperimentProtocol`, Task 5 real ClamAV/CDR/OCR runtime, Task 7 canonical
  page/quality contracts, and only synthetic or governance-approved rights-cleared documents.
- Produces: a versioned document/OCR Gold Set, candidate reports, and an approved-candidate evidence
  reference consumed by Task 7 configuration activation and Plan 09 document-quality aggregation.
  The runner cannot activate a threshold or mark an attachment ready.

- [ ] **Step 1: Write dataset integrity, split and coverage tests**

Require source-group-safe tuning/locked-holdout/hard-security splits under the Plan 01 protocol,
exact page/table/cell locator ground truth, page-level OCR quality labels, rights/governance
references and file hashes. Do not require or store word/block/cell confidence ground truth. Cover native
text, scanned text, mixed pages, tables, images, rotation, blur, low contrast, handwriting marked
unsupported where applicable, blank pages, multilingual/noisy tokens, maximum-page boundaries and
suspicious instruction text. No raw customer document may be committed or written to a report.

- [ ] **Step 2: Write document/OCR metric and hard-gate tests**

Implement hand-calculated tests for character/word error rate, page completeness, reading order,
table/cell extraction, locator accuracy, material-field extraction, page-level quality-classification
recall/false positives, optional page-score calibration for diagnostics only, suspicious-content
recall/false positives, latency and resource use. Report every metric by document/page/materiality/
OCR-quality slice. OCR score must not be reported or consumed as a fact-truth probability.
Malware/CDR bypass, missing page, locator corruption, dangerous instruction escaping its untrusted
classification, or low-confidence OCR solely verifying a high-materiality fact is a hard failure.

- [ ] **Step 3: Write runner isolation and evidence-binding tests**

Require explicit candidate IDs and threshold candidates, the Plan 01 protocol hash, exact engine/
sanitizer/config/environment hashes, per-trial rows, interval summaries and missing/error rows.
The locked holdout cannot be used to expand candidates. Test adapters and synthetic smoke reports
are marked `not_approved_for_activation`; no average score or page-quality score alone creates a
business threshold.

- [ ] **Step 4: Run evaluation tests and confirm failure**

```powershell
python -m pytest tests/evaluation/documents -q
```

Expected: FAIL because the dataset loader, metrics and runner do not exist.

- [ ] **Step 5: Implement the governed document/OCR harness and synthetic validation**

Implement the strict dataset loader, hand-verifiable metric functions, source-group split checks,
isolated candidate runner and signed Plan 01 report envelope. The runner receives already-sanitized
test inputs through the same Task 5 adapters used by runtime, never bypasses CDR to improve OCR
scores, and preserves page/table/cell locator truth and every per-trial error.

```powershell
python -m pytest tests/evaluation/documents -q
python -m packages.evaluation.documents.dataset validate --manifest artifacts/evaluation/document-ocr-v1/manifest.json
```

Expected: dataset and runner tests pass; no locked-holdout candidate report is produced.

- [ ] **Step 6: Stop for approval of the document/OCR experiment candidate space**

Present exact sanitizer/OCR versions, preprocessing and threshold candidates, dataset rights and
source-group splits, protocol hash, primary/secondary metrics, hard gates, repetitions, latency
policy, cost/resource ceiling and stop/tie rules. User approval creates the bounded
`approved-document-ocr-candidates.json`; it permits evaluation only and does not approve a threshold
or activate attachment processing. Rejecting or not answering keeps the experiment unconfigured.

- [ ] **Step 7: Execute locked-holdout candidates and preserve non-activating reports**

```powershell
python -m packages.evaluation.documents.runner run --manifest artifacts/evaluation/document-ocr-v1/manifest.json --candidate-config artifacts/evaluation/approved-document-ocr-candidates.json --write-report-dir artifacts/evaluation/plan03/document-ocr
```

Expected: every enumerated candidate produces a signed report or explicit error; the runner does
not add candidates, select a threshold, or activate configuration. Plan 09 later binds eligible
reports to approved business thresholds/UAT. Until then attachment processing stays fail closed
where the missing threshold is required.

- [ ] **Step 8: Write the end-to-end acceptance matrix**

At minimum include:

- file/count/aggregate byte/page limits and concurrent admission;
- malware, mismatch, password protection, sanitizer/OCR outage, and suspicious instructions;
- all canonical page types and low-confidence OCR materiality handling;
- cross-tenant and cross-Case attempts at API, repository, object, Job, Milvus, and Evidence layers;
- duplicate upload, processing event, index event, Evidence proposal, and attestation;
- Worker crash before/after each durable boundary, lease expiry, stale finalization, cancellation,
  finite retry exhaustion, and Watchdog recovery;
- deterministic upsert, Strong readback mismatch, one missing Child, wrong hash/version/config,
  old source, unexpected entity, reconciliation, and readiness;
- original object never returned; sanitized object requires authorization;
- legacy attachment isolation and explicit reprocessing;
- active not-ready attachment blocks Run; all ready/ready-with-warning allows Run;
- conflict coexistence, supersession, no hard delete, and immutable audit linkage.

- [ ] **Step 9: Run focused integration and security suites**

Run:

```powershell
docker compose --profile file-safety --profile milvus up -d
python -m pytest tests/integration/test_attachment_evidence_pipeline.py tests/integration/test_milvus_worker_recovery.py -q
python -m pytest tests/security/test_attachment_tenant_isolation.py tests/security/test_document_prompt_injection.py tests/security/test_milvus_candidate_validation.py -q
python -m pytest tests/e2e/test_attachment_readiness_run_gate.py -q
python -m pytest tests/evaluation/documents -q
python scripts/fault_injection/plan03_crash_matrix.py --assert-recovery
```

Expected: all commands exit 0. Each injected crash leaves one recoverable authoritative operation;
no duplicate Milvus entity or Evidence item is created.

- [ ] **Step 10: Run Plan 01 and Plan 02 protected regressions**

Run:

```powershell
python -m pytest tests/security apps/api/tests/auth apps/api/tests/audit -q
python -m pytest apps/api/tests/conversations apps/api/tests/runs tests/reliability -q
```

Expected: all previously passing protected suites remain green. If actual repository test paths
differ, enumerate the equivalent commands in the execution record; do not silently skip them.

- [ ] **Step 11: Commit**

```powershell
git add aus-finops-ai-copilot/packages/evaluation/documents aus-finops-ai-copilot/tests/evaluation/documents aus-finops-ai-copilot/artifacts/evaluation/document-ocr-v1 aus-finops-ai-copilot/artifacts/evaluation/document-ocr-candidates.schema.json aus-finops-ai-copilot/docs/evaluation/plan03-document-ocr-experiment.md aus-finops-ai-copilot/tests/integration aus-finops-ai-copilot/tests/security aus-finops-ai-copilot/tests/e2e aus-finops-ai-copilot/scripts/fault_injection
git commit -m "test: evaluate document quality and attachment recovery"
```

### Task 18: Record operations, migration behavior, and the Plan 03 validation gate

**Files:**
- Create: `aus-finops-ai-copilot/docs/adr/008-attachment-safety-and-evidence-ledger.md`
- Create: `aus-finops-ai-copilot/docs/operations/attachment-processing.md`
- Create: `aus-finops-ai-copilot/docs/operations/milvus-worker.md`
- Create: `aus-finops-ai-copilot/docs/migrations/plan03-attachment-evidence-ledger.md`
- Create: `aus-finops-ai-copilot/docs/validation/plan03-validation.md`
- Modify: `aus-finops-ai-copilot/README.md`
- Modify: `docs/superpowers/plans/2026-07-27-au-finops-agentic-rag-master-roadmap.md`

- [ ] **Step 1: Document exact truth, boundaries, and recovery procedures**

ADR 008 records: safe PDF coordinates, fail-closed tool availability, PostgreSQL authority, one
Child/one Job, source reconciliation, Milvus Worker naming/identity, and Evidence Service authority.
Operational docs cover lease/heartbeat/Watchdog, Job inspection without content disclosure,
quarantine, cancellation, reprocessing, Milvus reconciliation, alert meaning, and Kill Switch
interaction.

Migration documentation records that legacy attachments become `legacy_reference`, old citations
remain read-only legacy records, no old artifact is auto-indexed or auto-promoted to Evidence, and
rollback restores old application binaries while leaving additive tables inert. Because indexed
copies are rebuildable, Milvus rollback is Alias/config rollback after validation—not deletion of
PostgreSQL truth.

- [ ] **Step 2: Record actual version and compatibility evidence**

Capture exact container image digests and package versions selected by Plan 01 compatibility tests,
supported local platform constraints, schema/config versions, and every command actually run.
Never change a floating image tag without rerunning compatibility and security tests.

- [ ] **Step 3: Run the full Plan 03 validation gate**

Run from `aus-finops-ai-copilot`:

```powershell
python -m alembic -c apps/api/alembic.ini upgrade head
python -m alembic -c apps/api/alembic.ini downgrade -1
python -m alembic -c apps/api/alembic.ini upgrade head
python -m pytest apps/api/tests/attachments apps/api/tests/evidence apps/api/tests/search_index apps/milvus_worker/tests apps/worker/tests tests/file_safety tests/ingestion tests/integrations tests/integration tests/security tests/e2e -q
python -m ruff check apps packages tests
python -m mypy apps packages
docker compose --profile file-safety --profile milvus config
```

Expected: every command exits 0. Paste command, timestamp, exit code, and concise output summary into
`docs/validation/plan03-validation.md`. Do not write “all tests pass” without this evidence.

- [ ] **Step 4: Update roadmap status without overstating later plans**

Mark Plan 03 implemented only after the gate passes. Explicitly state that retrieval activation and
ranking (Plan 04), Agent graph consumption (Plan 05), Draft/Citation/Compliance (Plan 06),
historical experience (Plan 07), approval/export UI (Plan 08), and final operations/evaluation
(Plan 09) remain incomplete.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/docs aus-finops-ai-copilot/README.md docs/superpowers/plans/2026-07-27-au-finops-agentic-rag-master-roadmap.md
git commit -m "docs: record plan 03 attachment evidence delivery"
```

---

## Plan 03 Exit Criteria

Plan 03 is complete only when all of the following are demonstrated with actual test output:

- Uploads are streamed, opaque, tenant/Case scoped, and limited to 10 files, 20,000,000 bytes per
  file, 100,000,000 active bytes, and 300 sanitized PDF pages.
- ClamAV, isolated CDR, OCR, parsing, Prompt Injection findings, and dependency failures execute
  fail closed; no fake successful provider exists.
- Only the newly processed attachment is rejected when actual pages would exceed the Case cap.
- Every active attachment has an immutable source version and is `ready`/`ready_with_warning`
  only after all authoritative Child records, deterministic Milvus upserts, Strong readbacks, and
  source reconciliation complete.
- `search_index_jobs` and Outbox are visibly separate; duplicate Celery delivery and Worker crashes
  do not create duplicate entities or allow stale completion.
- Milvus is a rebuildable retrieval copy; PostgreSQL remains source/page/Chunk/Evidence/readiness
  truth. No stable Alias is activated without Plan 04 evaluation.
- Evidence changes only through `EvidenceService`; conflicts coexist, old records are superseded
  rather than overwritten, and low-confidence OCR cannot solely verify a high-materiality fact.
- Cross-tenant access, document Prompt Injection, unsafe original download, Agent direct Evidence
  writes, and Run start with a not-ready active attachment are rejected by deterministic code.
- Legacy attachments remain `legacy_reference` until explicitly and successfully reprocessed.
- `StructuredDataProvider` exists but explicitly returns `NOT_CONFIGURED`.

## Explicit Deferrals

- Retrieval query construction, native RRF, external reranking, PostgreSQL final candidate
  validation, Gold Set evaluation, and controlled Alias activation: Plan 04.
- Six-Agent graph behavior and Case Facts full attachment scan: Plan 05.
- Draft Version, enforceable Draft Citation FK, full Citation/Compliance regeneration, approval,
  and export: Plan 06.
- Tenant historical experience privacy, review, publication, withdrawal, and retrieval: Plan 07.
- Human review/export UI: Plan 08.
- Production topology, production migration/cutover/rollback, performance SLO, final capacity,
  retention, and operational hardening: Plan 09 or a separately approved production plan.
- Concrete chunk sizes/overlap, OCR thresholds, embedding model/dimension, Milvus parameters,
  Worker timing/pool sizes, and business quality thresholds remain experiment-derived versioned
  configuration. This plan supplies enforcement and test injection points, not guessed values.

## Plan Author Self-Review Checklist

- [ ] Every file path is either present in the baseline or explicitly marked Create/Modify.
- [ ] Every behavior-changing task begins with a failing test and includes the expected failure.
- [ ] No test depends on an unspecified production model, vector dimension, chunk size, threshold,
  lease duration, retry schedule, or SLO.
- [ ] PostgreSQL transaction boundaries, idempotency keys, CAS/lease fields, heartbeat, Watchdog,
  crash recovery, and cancellation are explicit.
- [ ] Outbox delivery and `search_index_jobs` business work are never conflated.
- [ ] Only the dedicated Milvus Worker writes managed entities; Strong primary-key readback and
  source reconciliation precede readiness.
- [ ] No Agent, route, Worker, Prompt, or repository bypasses authorization, tenant scope,
  Evidence Service, or Run admission.
- [ ] Legacy behavior conflicting with the target design is named as a migration gap, not silently
  retained.
- [ ] Later-plan features are not falsely claimed complete.
- [ ] Implementation remains blocked until this plan, the remaining plans, and cross-plan review
  receive explicit user approval.
