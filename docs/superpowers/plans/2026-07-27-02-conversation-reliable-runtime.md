# Conversation and Reliable Runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Do not begin execution until the user has approved this plan and all nine plans in the master roadmap.

**Goal:** Build one durable Case Conversation, one-active-Turn concurrency, append-only messages, retryable Run attempts, Transactional Outbox delivery, persistent SSE events, PostgreSQL LangGraph checkpoints, cooperative cancellation, interrupt/resume, leases, heartbeats, and crash recovery without treating Celery as business truth.

**Architecture:** PostgreSQL owns Conversation, Message, Turn, Run, Outbox, event, interrupt, idempotency, and lease state. A committed Turn transaction creates the user message, Turn, first Run attempt, `agent.run.requested` Outbox event, audit event, and initial SSE event atomically. A separate Dispatcher sends only `run_id` to the `agent_interactive` Celery queue; an Agent Worker reloads trusted state, claims a lease, and executes through a PostgreSQL-backed LangGraph Checkpointer with `thread_id=run_id`. Domain writes commit before node checkpoints and carry `run_id + node_id + operation_key`, so replay after a crash is safe. The six-Agent graph remains disabled until Plan 05.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 async, Alembic, PostgreSQL 16, LangGraph PostgreSQL Checkpointer selected by compatibility test, Celery, Redis broker, Server-Sent Events, pytest/pytest-asyncio, Docker Compose.

## Global Constraints

- Run Python, Alembic, Docker, npm, and test commands from `aus-finops-ai-copilot/` unless a task
  explicitly says otherwise. Run Git commands whose pathspec starts with `aus-finops-ai-copilot/`
  from the workspace root; switch directories explicitly instead of relying on an implicit cwd.
- Plan 01 is a required dependency. Use its `AuthorizedActor`, deterministic permissions,
  resource-scope checks, immutable audit, versioned configuration, and Kill Switch services.
- One Case has one long-lived primary Conversation.
- One Conversation can have only one active Turn. Active means `accepted`, `running`, or
  `cancelling`; `awaiting_human` is represented by the Run while its Turn remains `running`.
- There is no user-message queue. A second message for the same Conversation returns a conflict;
  it is not stored for later processing.
- Different Cases and Conversations can execute in parallel.
- The active Turn blocks mutations to AI-relevant Case fields and attachment membership, but does
  not block authorized reads or downloads.
- A normal Turn has one Run. Worker crash recovery reuses the same Run and checkpoint. Only a
  controlled retry after an unrecoverable terminal Run creates a new attempt under the same Turn.
- PostgreSQL Run state is business truth. Celery Task state and Celery result backend are not.
- Celery messages for interactive Agent execution contain only `run_id`.
- The API transaction writes Message, Turn, Run, Outbox, audit, and initial `run_queued` event
  before returning `202`.
- The Dispatcher is the only component that converts Outbox events to Celery messages. It uses
  at-least-once delivery; duplicate delivery is expected.
- Workers claim Run leases, heartbeat them, and fail closed on tenant/Case/actor mismatch.
- All Run state changes use a version compare-and-swap and append an immutable `run_events` record
  plus audit in the same business transaction.
- Every domain write initiated by a graph node uses
  `(run_id, node_id, operation_key)` as a unique idempotency identity.
- Checkpoints contain lightweight typed Run State and domain object references, not raw Case text,
  complete messages, attachments, Evidence bodies, Draft bodies, prompts, tool returns, secrets,
  vectors, or hidden chain of thought.
- PostgreSQL Checkpointer is mandatory for integration and deployed development runtime.
  `InMemorySaver` is limited to isolated unit tests.
- `LangGraph configurable.thread_id` is exactly the `run_id`.
- LangGraph Store is not used.
- Interrupt releases the Worker but retains the Conversation's active Turn lock.
- Resume continues the same Run from its checkpoint. A generic public endpoint cannot inject
  arbitrary resume data; approved domain services resolve an interrupt by reference.
- Cancellation is cooperative. It never force-kills a domain transaction or publishes temporary
  candidates.
- SSE persists business-level events only. It never exposes prompts, raw tool output, hidden
  reasoning, stack traces, secrets, or unredacted PII.
- SSE disconnection does not cancel a Run. Reconnection uses a durable numeric cursor.
- Closed legacy Cases remain read-only and do not automatically receive a new Conversation. Open
  legacy Cases migrate lazily. Old `workflow_runs`, `workflow_steps`, and LLM outputs remain
  `legacy_reference`; they do not become new Run State, Evidence, or Draft truth.
- The old synchronous Graph directly writes business tables and therefore cannot be the active
  target runtime. Do not wrap it and claim the six-Agent architecture is complete.
- Exact lease duration, heartbeat cadence, dispatcher batch size, retry limits/backoff, SSE polling
  cadence, message size limit, per-tenant concurrency quota, Worker count, autoscaling, SLO, and
  event retention are not guessed. Tests inject explicit values; a fault/capacity experiment
  produces a versioned development configuration before runtime enablement.
- Plan 02 performs no automatic deletion of Messages, checkpoints, Outbox history, or Run events.
  Retention and legal-hold-aware cleanup remain disabled until Plan 09 fixes approved values.
- Until Plan 03 supplies the authoritative attachment readiness precondition and Plan 05 supplies
  the six-Agent graph, user-facing Turn execution remains explicitly disabled. Tests use named test
  adapters and cannot be presented as an integrated business workflow.
- No production deployment topology, production data migration, traffic cutover, or production
  rollback is included.

---

## Confirmed Implementation Decisions

The Source of Truth fixes the runtime semantics. The user confirmed all six implementation
decisions below on 2026-07-29:

1. **Conversation creation (recommended):** create a Conversation in the same transaction as every
   new Case. For an existing open Case, create it lazily on the first authorized
   `/conversation/start`. For a closed Case, return `legacy_case_read_only` and do not create one.
2. **Message confidentiality (recommended):** store message and future summary bodies as
   application-encrypted AES-256-GCM ciphertext with a versioned `MessageCipher` provider. Store a
   keyed HMAC-SHA256 content fingerprint instead of a plaintext hash. Development uses a dedicated
   local key from an ignored environment file; production KMS/envelope-key topology remains a
   separate deployment decision.
3. **Legacy APIs (recommended):** retain authorized GET access to old workflow runs/steps under a
   clearly marked `legacy_reference` response. Return `410 Gone` from old trigger/continue mutation
   endpoints; never silently route them to the new runtime.
4. **Technical retry authorization (recommended):** a Case Handler with `case.run` may retry only a
   terminal Run whose deterministic `error_code` is classified retryable. Completed, cancelled,
   awaiting-human, hard-safety, authorization, and business-conflict states cannot be retried.
5. **SSE cursor (recommended):** use a globally monotonic PostgreSQL `BIGINT` event ID as the
   durable cursor, while every query still requires tenant and Run scope. This simplifies reconnect
   and avoids reusing cursor values.
6. **Reliability tuning (recommended):** do not enable the development runtime with arbitrary
   timing defaults. Execute the candidate sweep in Task 16, present the evidence, then activate one
   versioned `runtime.reliability` configuration with user approval.
7. **Case input version and CAS (confirmed 2026-08-12):** every new Case starts at version `1`.
   The API returns the version, and every AI-relevant Case mutation must carry `expected_version`.
   In the same database transaction, the service locks the authorized Case, compares that value,
   then increments the version exactly once with the mutation. A stale value returns
   `409 case_version_conflict`; it never silently overwrites a newer Case. AI-relevant inputs are
   complaint text, channel, product area, customer reference, vulnerability/hardship flags,
   priority, Agent-projected metadata, and attachment membership or readiness. The accepted Run
   stores the exact input Case version. A duplicate `client_request_id` returns its original Turn
   and Run before Case-version validation, so a network retry remains idempotent after later Case
   changes. Turn acceptance then locks the Case before creation of the Message, Turn, Run, Outbox,
   event, and audit records, and rejects a mismatched submitted Case version with
   `case_version_conflict`.

## Current-State Evidence and Migration Gaps

- `WorkflowRun` represents a single legacy trigger; no Conversation, Message, Turn, attempt number,
  active-turn lock, lease, heartbeat, interrupt, budget reference, or optimistic version exists.
- `CaseService.trigger_workflow()` creates a legacy Run and calls `celery_client.send_task()` before
  the surrounding request transaction has committed. A broker failure mutates the Run to failed;
  a process crash between database and broker operations can lose or duplicate work.
- API and redraft Celery payloads contain `case_id`, `tenant_id`, and `user_id`, even though the
  Worker should load trusted inputs by `run_id`.
- the API and Worker configure Redis as a result backend even though the database is supposed to be
  authoritative.
- `execute_complaint_workflow()` takes four caller-supplied identifiers, uses a synchronous session,
  runs the whole Graph in one invocation, and writes raw exception text to `error_message`.
- the current Graph has no Checkpointer and calls `compiled.invoke(initial_state)` without
  `configurable.thread_id`.
- the current Worker marks a redelivered Run `running` without a lease or version check.
- Worker failure marks the Run terminal rather than recovering the same Run from a checkpoint.
- the existing review continuation creates and enqueues another Run directly, without Outbox,
  attempt semantics, or reliable idempotency.
- `WorkflowStep` stores free-form input/output snapshots and errors that may contain sensitive
  material.
- no persistent SSE event table or reconnect cursor exists.
- no Dispatcher, Outbox, run lease, heartbeat, Watchdog, cancellation boundary, or retry policy
  exists.
- `Case.current_run_id` points at the legacy model and cannot represent a long-lived Conversation
  with multiple Turns and Run attempts.

## Target Domain Contracts

### State enums

Create shared enums in `packages/schemas/runtime_types.py` and import them from API and Worker code.
`apps/api/app/domain/runtime/types.py` contains the API-domain DTOs built from these shared enums:

```python
class ConversationStatus(StrEnum):
    ACTIVE = "active"
    CLOSED = "closed"
    ARCHIVED = "archived"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class MessageType(StrEnum):
    INITIAL_ANALYSIS_COMMAND = "initial_analysis_command"
    USER_REQUEST = "user_request"
    ASSISTANT_RESPONSE = "assistant_response"
    SYSTEM_NOTICE = "system_notice"


class TurnType(StrEnum):
    INITIAL_ANALYSIS = "initial_analysis"
    PENDING_CLASSIFICATION = "pending_classification"
    DRAFT_REVISION = "draft_revision"
    CASE_QUESTION = "case_question"
    MIXED_INTENT = "mixed_intent"
    MANUAL_EDIT_VALIDATION = "manual_edit_validation"


class TurnRequestKind(StrEnum):
    INITIAL_ANALYSIS = "initial_analysis"
    USER_MESSAGE = "user_message"
    MANUAL_EDIT_VALIDATION = "manual_edit_validation"


class TurnStatus(StrEnum):
    ACCEPTED = "accepted"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RunStatus(StrEnum):
    QUEUED = "queued"
    LEASED = "leased"
    RUNNING = "running"
    CANCELLING = "cancelling"
    INTERRUPTED = "interrupted"
    AWAITING_HUMAN = "awaiting_human"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RESOURCE_LIMIT_REACHED = "resource_limit_reached"


class OutboxStatus(StrEnum):
    PENDING = "pending"
    LEASED = "leased"
    DISPATCHED = "dispatched"
    DEAD_LETTER = "dead_letter"


class InterruptStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"
```

State changes are allowed only through transition maps in
`apps/api/app/domain/runtime/state_machines.py`. No caller directly assigns a status.

### Runtime state

Create in `packages/schemas/runtime_state.py`:

```python
class DomainObjectRef(BaseModel):
    object_type: str
    object_id: UUID
    version: int
    content_hash: str | None = None


class RuntimeInterruptRef(BaseModel):
    interrupt_id: UUID
    interrupt_type: str
    domain_task_type: str
    domain_task_id: UUID
    version: int


class RuntimeRunState(BaseModel):
    schema_version: Literal["1"]
    run_id: UUID
    turn_id: UUID
    conversation_id: UUID
    tenant_id: UUID
    case_id: UUID
    triggering_actor_id: UUID
    turn_request_message_id: UUID
    turn_type: TurnType
    validated_plan_ref: DomainObjectRef | None = None
    current_node_id: str | None = None
    completed_node_ids: Sequence[str] = Field(default_factory=tuple)
    domain_refs: Sequence[DomainObjectRef] = Field(default_factory=tuple)
    budget_snapshot_ref: DomainObjectRef | None = None
    interrupt_ref: RuntimeInterruptRef | None = None
    last_business_event_id: int | None = None
```

`RuntimeRunState` validators reject keys or values that contain raw text fields, messages, prompts,
tool output, secrets, vectors, hidden reasoning, or serialized domain objects.

Create the remaining shared runtime DTOs in `packages/schemas/runtime_types.py`:

```python
class EncryptedPayload(BaseModel):
    ciphertext: bytes
    nonce: bytes
    key_version: str
    content_fingerprint: str


class DomainResultRef(BaseModel):
    result_type: str
    result_id: UUID
    result_version: int
    content_hash: str | None = None


class PreconditionResult(BaseModel):
    allowed: bool
    code: str
    blocking_refs: Sequence[DomainResultRef] = Field(default_factory=tuple)


class ClaimedRun(BaseModel):
    run_id: UUID
    tenant_id: UUID
    case_id: UUID
    conversation_id: UUID
    turn_id: UUID
    attempt_no: PositiveInt
    status: RunStatus
    version: PositiveInt
    lease_owner: str
    lease_expires_at: datetime
    checkpoint_thread_id: str


class ClaimRejected(BaseModel):
    run_id: UUID
    code: Literal["terminal", "lease_held", "not_dispatchable", "scope_invalid"]


class GraphExecutionOutcome(BaseModel):
    outcome: Literal[
        "completed",
        "failed",
        "cancelled",
        "interrupted",
        "resource_limit_reached",
    ]
    error_code: str | None = None
    interrupt_ref: RuntimeInterruptRef | None = None


class CheckpointSummary(BaseModel):
    thread_id: str
    checkpoint_id: str
    current_node_id: str | None
    completed_node_ids: Sequence[str] = Field(default_factory=tuple)
    pending_interrupt_id: UUID | None = None


class OpenInterruptRequest(BaseModel):
    interrupt_type: str
    domain_task_type: str
    domain_task_id: UUID
    required_permission: str


class RunControlResponse(BaseModel):
    run_id: UUID
    turn_id: UUID
    run_status: RunStatus
    turn_status: TurnStatus
    version: PositiveInt
```

### Service ports

```python
class TurnStartPrecondition(Protocol):
    async def check(
        self,
        *,
        actor: AuthorizedActor,
        case_id: UUID,
        case_version: int,
        request_kind: TurnRequestKind,
    ) -> PreconditionResult:
        raise NotImplementedError


class GraphExecutionPort(Protocol):
    async def execute(
        self,
        *,
        claimed_run: ClaimedRun,
        initial_state: RuntimeRunState,
        thread_id: str,
        cancellation: CancellationProbe,
    ) -> GraphExecutionOutcome:
        raise NotImplementedError


class CancellationProbe(Protocol):
    async def raise_if_requested(self, *, run_id: UUID, expected_version: int) -> None:
        raise NotImplementedError
```

The deployed `GraphExecutionPort` is a fail-closed `GraphRuntimeNotEnabled` adapter until Plan 05.
The endpoint is likewise blocked by an explicit precondition until Plans 03 and 05 are complete.

### API response

```python
class TurnAcceptedResponse(BaseModel):
    conversation_id: UUID
    turn_id: UUID
    run_id: UUID
    event_cursor: int
    duplicate_request: bool


class ConversationRef(BaseModel):
    conversation_id: UUID
    case_id: UUID
    version: PositiveInt


class ConversationResponse(BaseModel):
    conversation_id: UUID
    case_id: UUID
    status: ConversationStatus
    active_turn_id: UUID | None
    summary_cursor: NonNegativeInt
    version: PositiveInt
```

Both start and subsequent Turn endpoints require `Idempotency-Key` as a UUID and return the same
identifiers for a repeated request.

### Task 1: Freeze the Legacy Runtime Gaps

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_legacy_runtime_baseline.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/__init__.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/runtime/__init__.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/runtime/test_legacy_worker_baseline.py`

**Interfaces:**

- Consumes: existing `CaseService.trigger_workflow`, legacy Celery task, and Graph sources.
- Produces: strict expected-failure tests that are converted to passing safety regressions by
  Tasks 7–15.

- [ ] **Step 1: Write strict expected-failure source and behavior tests**

```python
@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: API sends Celery before transactional Outbox commit",
)
def test_legacy_trigger_has_no_transactional_outbox() -> None:
    source = inspect.getsource(CaseService.trigger_workflow)
    assert "outbox_repo.append" in source
    assert "celery_client.send_task" not in source


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: Worker task accepts untrusted scope identifiers",
)
def test_agent_task_payload_contains_only_run_id() -> None:
    signature = inspect.signature(execute_complaint_workflow)
    assert tuple(signature.parameters) == ("self", "run_id")
```

Add strict XFAILs for missing active-Turn partial index, Checkpointer, lease/heartbeat, persistent
SSE cursor, same-Run crash resume, cooperative cancellation, and Celery result independence.

- [ ] **Step 2: Run the baseline**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_legacy_runtime_baseline.py apps/worker/tests/runtime/test_legacy_worker_baseline.py -q
```

Expected: every declared migration gap reports `XFAIL`; none reports `XPASS`.

- [ ] **Step 3: Commit the baseline**

```powershell
git add aus-finops-ai-copilot/apps/api/tests/runtime aus-finops-ai-copilot/apps/worker/tests
git commit -m "test: freeze legacy runtime gaps"
```

### Task 2: Define Runtime Types and Deterministic State Machines

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/domain/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/runtime/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/runtime/types.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/runtime/state_machines.py`
- Create: `aus-finops-ai-copilot/packages/schemas/runtime_types.py`
- Create: `aus-finops-ai-copilot/packages/schemas/runtime_state.py`
- Modify: `aus-finops-ai-copilot/packages/schemas/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_state_machines.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_runtime_state.py`

**Interfaces:**

- Consumes: Plan 01 `AuthorizedActor`.
- Produces: enums and `RuntimeRunState` used by migrations, services, Worker, and Checkpointer.

- [ ] **Step 1: Write failing transition tests**

```python
@pytest.mark.parametrize(
    ("current", "target"),
    [
        (RunStatus.QUEUED, RunStatus.LEASED),
        (RunStatus.LEASED, RunStatus.RUNNING),
        (RunStatus.RUNNING, RunStatus.INTERRUPTED),
        (RunStatus.INTERRUPTED, RunStatus.AWAITING_HUMAN),
        (RunStatus.AWAITING_HUMAN, RunStatus.QUEUED),
        (RunStatus.RUNNING, RunStatus.CANCELLING),
        (RunStatus.CANCELLING, RunStatus.CANCELLED),
    ],
)
def test_allowed_run_transitions(current: RunStatus, target: RunStatus) -> None:
    require_run_transition(current=current, target=target)


def test_completed_run_cannot_return_to_running() -> None:
    with pytest.raises(InvalidRunTransition):
        require_run_transition(
            current=RunStatus.COMPLETED,
            target=RunStatus.RUNNING,
        )
```

Also cover every terminal/illegal edge and Turn/Outbox/Interrupt transitions.

- [ ] **Step 2: Run state-machine tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_state_machines.py -q
```

Expected: FAIL because the runtime domain package does not exist.

- [ ] **Step 3: Implement enums and transition maps**

```python
RUN_TRANSITIONS: Final[Mapping[RunStatus, frozenset[RunStatus]]] = {
    RunStatus.QUEUED: frozenset({RunStatus.LEASED, RunStatus.CANCELLING}),
    RunStatus.LEASED: frozenset(
        {
            RunStatus.RUNNING,
            RunStatus.CANCELLING,
            RunStatus.FAILED,
            RunStatus.QUEUED,
        }
    ),
    RunStatus.RUNNING: frozenset(
        {
            RunStatus.COMPLETED,
            RunStatus.FAILED,
            RunStatus.CANCELLING,
            RunStatus.INTERRUPTED,
            RunStatus.RESOURCE_LIMIT_REACHED,
            RunStatus.QUEUED,
        }
    ),
    RunStatus.CANCELLING: frozenset({RunStatus.CANCELLED, RunStatus.FAILED}),
    RunStatus.INTERRUPTED: frozenset({RunStatus.AWAITING_HUMAN, RunStatus.FAILED}),
    RunStatus.AWAITING_HUMAN: frozenset(
        {RunStatus.QUEUED, RunStatus.CANCELLING, RunStatus.FAILED}
    ),
    RunStatus.COMPLETED: frozenset(),
    RunStatus.FAILED: frozenset(),
    RunStatus.CANCELLED: frozenset(),
    RunStatus.RESOURCE_LIMIT_REACHED: frozenset(),
}
```

A retry creates a new Run; it never transitions a terminal Run back to queued.
`RUNNING → QUEUED` and `LEASED → QUEUED` require transition reason
`worker_crash_recovery`, an expired lease, and Watchdog authority. Ordinary services cannot use
these edges. Turn transition `FAILED → ACCEPTED` likewise requires
`technical_retry_reacquire`; it succeeds only while holding the Conversation row lock and only when
no different Turn has become active.

Implement the other maps exactly:

```python
TURN_TRANSITIONS: Final[Mapping[TurnStatus, frozenset[TurnStatus]]] = {
    TurnStatus.ACCEPTED: frozenset(
        {TurnStatus.RUNNING, TurnStatus.CANCELLING, TurnStatus.FAILED}
    ),
    TurnStatus.RUNNING: frozenset(
        {
            TurnStatus.COMPLETED,
            TurnStatus.FAILED,
            TurnStatus.CANCELLING,
        }
    ),
    TurnStatus.CANCELLING: frozenset(
        {TurnStatus.CANCELLED, TurnStatus.FAILED}
    ),
    TurnStatus.FAILED: frozenset({TurnStatus.ACCEPTED}),
    TurnStatus.COMPLETED: frozenset(),
    TurnStatus.CANCELLED: frozenset(),
}

OUTBOX_TRANSITIONS: Final[Mapping[OutboxStatus, frozenset[OutboxStatus]]] = {
    OutboxStatus.PENDING: frozenset({OutboxStatus.LEASED}),
    OutboxStatus.LEASED: frozenset(
        {
            OutboxStatus.PENDING,
            OutboxStatus.DISPATCHED,
            OutboxStatus.DEAD_LETTER,
        }
    ),
    OutboxStatus.DISPATCHED: frozenset(),
    OutboxStatus.DEAD_LETTER: frozenset(),
}

INTERRUPT_TRANSITIONS: Final[
    Mapping[InterruptStatus, frozenset[InterruptStatus]]
] = {
    InterruptStatus.OPEN: frozenset(
        {
            InterruptStatus.RESOLVED,
            InterruptStatus.CANCELLED,
            InterruptStatus.SUPERSEDED,
        }
    ),
    InterruptStatus.RESOLVED: frozenset(),
    InterruptStatus.CANCELLED: frozenset(),
    InterruptStatus.SUPERSEDED: frozenset(),
}
```

- [ ] **Step 4: Write failing Run State safety tests**

Test that `RuntimeRunState` accepts UUID/version references and rejects `complaint_text`,
`message_content`, `prompt`, `tool_output`, `chain_of_thought`, vectors, and nested raw body keys.

- [ ] **Step 5: Implement the typed state and validators**

Use Pydantic `extra="forbid"` and a recursive forbidden-key validator. Serialize UUIDs and tuples
deterministically.

- [ ] **Step 6: Run focused tests**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_state_machines.py apps/api/tests/runtime/test_runtime_state.py -q
python -m ruff check apps/api/app/domain/runtime packages/schemas/runtime_state.py
python -m mypy apps/api/app/domain/runtime packages/schemas/runtime_state.py
```

Expected: all pass.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/domain aus-finops-ai-copilot/packages/schemas aus-finops-ai-copilot/apps/api/tests/runtime
git commit -m "feat: define reliable runtime state machines"
```

### Task 3: Add the Conversation and Reliable Runtime Migration

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0003_conversation_reliable_runtime.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_runtime_migration.py`
- Create: `aus-finops-ai-copilot/docs/migrations/0003-conversation-reliable-runtime.md`

**Interfaces:**

- Consumes: Plan 01 revision `0002`.
- Produces: PostgreSQL schema and invariants for every Plan 02 service.

**Tables:**

- `conversations`: `conversation_id`, `tenant_id`, unique `case_id`, `status`,
  `active_turn_id`, `summary_cursor`, `next_message_sequence`, `version`, timestamps.
- `conversation_messages`: `message_id`, `tenant_id`, `conversation_id`, nullable `turn_id`,
  `role`, `message_type`, `content_ciphertext`, `content_nonce`, `content_key_version`,
  `content_fingerprint`, `created_by`, `sequence_no`, `created_at`.
- `conversation_turns`: `turn_id`, `tenant_id`, `conversation_id`, `user_message_id`,
  `turn_type`, `status`, `client_request_id`, `accepted_at`, `started_at`, `completed_at`,
  `terminal_run_id`, `cancel_requested_at`, `version`.
- `conversation_summaries`: `summary_id`, `tenant_id`, `conversation_id`,
  `from_sequence_no`, `to_sequence_no`, `schema_version`, encrypted structured/natural summary
  payload columns, `source_message_fingerprints`, `created_by_run_id`, `created_at`.
- `agent_runs`: `run_id`, `tenant_id`, `case_id`, `conversation_id`, `turn_id`, `attempt_no`,
  `retry_of_run_id`, `client_request_id`, `status`, `turn_type`, `validated_plan_ref`,
  `current_node`, `lease_owner`, `lease_expires_at`, `heartbeat_at`, `checkpoint_thread_id`,
  `budget_snapshot_ref`, `triggered_by_user_id`, `triggered_by_membership_id`,
  `actor_roles_snapshot`, `error_code`, `error_details_ref`, `started_at`, `completed_at`,
  `version`, timestamps.
- `run_operations`: `operation_id`, `tenant_id`, `run_id`, `node_id`, `operation_key`,
  `status`, `result_type`, `result_id`, `result_version`, `created_at`, `completed_at`.
- `runtime_interrupts`: `interrupt_id`, `tenant_id`, `run_id`, `interrupt_type`, `status`,
  `domain_task_type`, `domain_task_id`, `required_permission`, `resolution_type`,
  `resolution_id`, `resolved_by`, `opened_at`, `resolved_at`, `version`.
- `run_events`: global identity `event_id BIGINT`, `tenant_id`, `case_id`, `conversation_id`,
  `turn_id`, `run_id`, `event_key`, `event_type`, `schema_version`, `visibility`,
  `payload`, `created_at`.
- `outbox_events`: `outbox_event_id`, `tenant_id`, `aggregate_type`, `aggregate_id`,
  `event_type`, `reference_type`, `reference_id`, `routing_key`, `status`,
  `idempotency_key`, `available_at`, `dispatch_attempts`, `lease_owner`,
  `lease_expires_at`, `last_error_code`, `dispatched_at`, timestamps.

**Required constraints and indexes:**

- unique Conversation per Case;
- partial unique active Turn:
  `UNIQUE (conversation_id) WHERE status IN ('accepted','running','cancelling')`;
- unique message sequence per Conversation; content fingerprints are indexed for audit comparison
  but are not unique because a user may legitimately repeat a message;
- unique `(conversation_id, client_request_id)` for Turn idempotency;
- unique `(turn_id, attempt_no)` and `(turn_id, client_request_id)` for Run attempts;
- `checkpoint_thread_id = run_id::text`;
- unique `(run_id, node_id, operation_key)`;
- unique open interrupt per `(run_id, interrupt_type, domain_task_type, domain_task_id)`;
- unique `run_events.event_key`;
- unique Outbox `idempotency_key`;
- tenant-leading indexes for every tenant-owned lookup;
- append-only database triggers on messages, summaries, run events, and completed run operations;
- check constraints for status values, positive versions/attempts/sequences, lease-field pairing,
  and Outbox reference type/routing key.

Do not alter or backfill old `workflow_runs` into `agent_runs`. Do not repoint legacy citations or
review tasks.

- [ ] **Step 1: Write migration tests**

```python
def test_only_one_active_turn_per_conversation(postgres_migrated_to_0003) -> None:
    first = insert_active_turn(conversation_id=CONVERSATION_ID)
    assert first.status == TurnStatus.ACCEPTED
    with pytest.raises(IntegrityError):
        insert_active_turn(conversation_id=CONVERSATION_ID)


def test_different_conversations_can_have_active_turns(postgres_migrated_to_0003) -> None:
    insert_active_turn(conversation_id=CONVERSATION_A)
    insert_active_turn(conversation_id=CONVERSATION_B)
```

Also test append-only triggers, exact unique keys, global event cursor monotonicity, retryable
migration execution, and guarded downgrade.

- [ ] **Step 2: Run migration tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/integration/test_runtime_migration.py -q
```

Expected: FAIL because revision `0003` does not exist.

- [ ] **Step 3: Implement the migration**

Use explicit PostgreSQL enum/check definitions, partial indexes through Alembic operations, and
idempotent trigger creation. Record migration counts/checksum in Plan 01 `migration_runs`.

- [ ] **Step 4: Write the migration runbook**

Document upgrade from `0002`, retry behavior, verification queries, no-backfill treatment of legacy
Runs, forward-fix strategy, and downgrade refusal after new Messages/Turns/Runs/events exist.

- [ ] **Step 5: Verify migration**

Run:

```powershell
python -m pytest apps/api/tests/integration/test_runtime_migration.py -q
alembic -c apps/api/alembic.ini upgrade head
alembic -c apps/api/alembic.ini current
```

Expected: tests pass and current revision is `0003`.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/alembic/versions/0003_conversation_reliable_runtime.py aus-finops-ai-copilot/apps/api/tests/integration/test_runtime_migration.py aus-finops-ai-copilot/docs/migrations/0003-conversation-reliable-runtime.md
git commit -m "feat: add conversation runtime schema"
```

### Task 4: Add Focused ORM Models and Tenant-Scoped Repositories

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/models/conversation.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/runtime.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/workflow.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/conversation_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/runtime_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/outbox_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/run_event_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_runtime_repositories.py`

**Interfaces:**

```python
class ConversationRepository:
    async def get_for_case(
        self, *, tenant_id: UUID, case_id: UUID, for_update: bool = False
    ) -> Conversation | None:
        raise NotImplementedError

    async def reserve_message_sequence(
        self, *, tenant_id: UUID, conversation_id: UUID
    ) -> int:
        raise NotImplementedError

    async def insert_encrypted_message(
        self,
        *,
        tenant_id: UUID,
        conversation_id: UUID,
        turn_id: UUID | None,
        message_id: UUID,
        sequence_no: int,
        role: MessageRole,
        message_type: MessageType,
        encrypted: EncryptedPayload,
        created_by: UUID,
    ) -> ConversationMessage:
        raise NotImplementedError


class RunRepository:
    async def compare_and_swap_status(
        self,
        *,
        tenant_id: UUID,
        run_id: UUID,
        expected_version: int,
        current_status: RunStatus,
        target_status: RunStatus,
        values: Mapping[str, JsonValue],
    ) -> AgentRun | None:
        raise NotImplementedError


class OutboxRepository:
    async def lease_batch(
        self,
        *,
        dispatcher_id: str,
        now: datetime,
        lease_until: datetime,
        batch_size: int,
    ) -> Sequence[OutboxEvent]:
        raise NotImplementedError
```

`workflow.py` keeps legacy ORM classes but adds explicit `legacy_reference` documentation and no
new write methods.

- [ ] **Step 1: Write failing repository tests**

Cover tenant mismatch, `FOR UPDATE` Conversation lookup, atomic sequence increment, CAS loss,
expired lease exclusion/inclusion, `SKIP LOCKED` behavior, tenant-fair batch ordering, and
append-only records.

- [ ] **Step 2: Run repository tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_runtime_repositories.py -q
```

Expected: FAIL because the models and repositories do not exist.

- [ ] **Step 3: Implement models**

Map every migration column explicitly. Disable accidental lazy-loading on security-sensitive
relationships and keep ciphertext fields as bytes.

- [ ] **Step 4: Implement tenant-scoped repositories**

Every public read/write requires `tenant_id` except the Dispatcher lease scan, whose query returns
tenant IDs but no business content.

- [ ] **Step 5: Run focused tests and static checks**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_runtime_repositories.py -q
python -m ruff check apps/api/app/models apps/api/app/repositories
python -m mypy apps/api/app/models apps/api/app/repositories
```

Expected: all pass.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/models aus-finops-ai-copilot/apps/api/app/repositories aus-finops-ai-copilot/apps/api/tests/runtime/test_runtime_repositories.py
git commit -m "feat: add conversation runtime persistence"
```

### Task 5: Encrypt Append-Only Conversation Content

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/security/message_cipher.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/config.py`
- Modify: `aus-finops-ai-copilot/.env.example`
- Modify: `aus-finops-ai-copilot/apps/api/.env.example`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_message_cipher.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_message_append_only.py`

**Interfaces:**

```python
class MessageCipher(Protocol):
    def encrypt(
        self, *, plaintext: str, associated_data: bytes
    ) -> EncryptedPayload:
        raise NotImplementedError

    def decrypt(
        self, *, encrypted: EncryptedPayload, associated_data: bytes
    ) -> str:
        raise NotImplementedError
```

Associated data is canonical
`tenant_id|conversation_id|message_id|sequence_no|message_type`. The HMAC fingerprint uses a
separate key derivation label from encryption.

- [ ] **Step 1: Write failing cryptographic contract tests**

Test round trip, random nonces, tamper detection, associated-data mismatch, key version selection,
fingerprint stability, no plaintext in ciphertext, invalid key length, and no key/plaintext in
captured logs.

- [ ] **Step 2: Run cipher tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_message_cipher.py -q
```

Expected: FAIL because `MessageCipher` does not exist.

- [ ] **Step 3: Implement AES-256-GCM provider**

Use the locked `cryptography` dependency directly. Configuration accepts versioned base64-encoded
32-byte local development keys only when `ENVIRONMENT=local`; staging/production startup rejects
the local provider.

- [ ] **Step 4: Write and run append-only integration tests**

Run:

```powershell
python -m pytest apps/api/tests/integration/test_message_append_only.py -q
```

Expected: FAIL because Conversation message writes are not yet wired through the cipher.

- [ ] **Step 5: Wire encrypted append/read projections**

Only `ConversationService` can decrypt after authorization. Repository responses used by
Dispatcher, metrics, and Worker lease code never include ciphertext.

- [ ] **Step 6: Verify**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_message_cipher.py apps/api/tests/integration/test_message_append_only.py -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/security/message_cipher.py aus-finops-ai-copilot/apps/api/app/config.py aus-finops-ai-copilot/.env.example aus-finops-ai-copilot/apps/api/.env.example aus-finops-ai-copilot/apps/api/tests
git commit -m "feat: encrypt append-only conversation content"
```

### Task 6: Implement Conversation Creation and Legacy Case Migration Rules

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/services/conversation_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/case_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/conversation.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_conversation_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_conversation_creation.py`

**Interfaces:**

```python
class ConversationService:
    async def create_for_new_case(
        self, *, actor: AuthorizedActor, case_id: UUID
    ) -> ConversationRef:
        raise NotImplementedError

    async def ensure_for_open_case(
        self, *, actor: AuthorizedActor, case_id: UUID
    ) -> ConversationRef:
        raise NotImplementedError

    async def get_for_case(
        self, *, actor: AuthorizedActor, case_id: UUID
    ) -> ConversationResponse | None:
        raise NotImplementedError
```

- [ ] **Step 1: Write failing behavior tests**

Test same-transaction new Case/Conversation creation, idempotent open-Case lazy creation,
concurrent lazy creation returning one Conversation, closed Case rejection, cross-tenant denial,
and no import of legacy Run/messages. Also race a new Turn against retrying a failed Turn and assert
only one obtains the Conversation's active-Turn slot.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_conversation_service.py apps/api/tests/integration/test_conversation_creation.py -q
```

Expected: FAIL because the service does not exist.

- [ ] **Step 3: Implement creation paths**

`CaseService.create_case()` calls `create_for_new_case()` inside the existing transaction.
`ensure_for_open_case()` catches the one-Conversation unique conflict and rereads the winning row.
It writes a migration audit event with `source="legacy_open_case"` but copies no old AI output.

- [ ] **Step 4: Verify**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_conversation_service.py apps/api/tests/integration/test_conversation_creation.py apps/api/tests/test_cases.py -q
```

Expected: all pass after Plan 01 test adaptation.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/conversation_service.py aus-finops-ai-copilot/apps/api/app/services/case_service.py aus-finops-ai-copilot/apps/api/app/schemas/conversation.py aus-finops-ai-copilot/apps/api/tests
git commit -m "feat: create one conversation per case"
```

### Task 7: Atomically Accept Message, Turn, Run, Outbox, Audit, and Initial Event

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/services/turn_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/run_event_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/runtime_preconditions.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/dependencies.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_turn_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_turn_concurrency.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_turn_transaction.py`

**Interfaces:**

```python
class TurnService:
    async def accept_initial_analysis(
        self,
        *,
        actor: AuthorizedActor,
        case_id: UUID,
        case_version: int,
        client_request_id: UUID,
    ) -> TurnAcceptedResponse:
        raise NotImplementedError

    async def accept_user_request(
        self,
        *,
        actor: AuthorizedActor,
        conversation_id: UUID,
        content: str,
        case_version: int,
        client_request_id: UUID,
    ) -> TurnAcceptedResponse:
        raise NotImplementedError
```

The transaction order is:

1. authorize actor and lock Conversation/Case;
2. check Kill Switch and `TurnStartPrecondition`;
3. return the existing response for duplicate `client_request_id`;
4. encrypt/append the command or user message;
5. insert active Turn and update `conversations.active_turn_id` by CAS;
6. insert Run attempt 1 with `checkpoint_thread_id=str(run_id)`;
7. insert `run_queued` event;
8. insert Outbox key `agent.run.requested:{run_id}:dispatch:1`;
9. append audit;
10. commit through request session and return `202`.

- [ ] **Step 1: Write failing same-Conversation race test**

```python
async def test_two_concurrent_turns_only_one_is_accepted(
    postgres_session_factory,
) -> None:
    results = await asyncio.gather(
        accept_turn(client_request_id=uuid4()),
        accept_turn(client_request_id=uuid4()),
        return_exceptions=True,
    )
    assert count_accepted(results) == 1
    assert count_conflicts(results) == 1
```

- [ ] **Step 2: Write failing transaction/idempotency tests**

Test duplicate request returns the same IDs, different Conversations both succeed, injected failure
after each transaction stage rolls everything back, and no Celery call occurs in the API process.

- [ ] **Step 3: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_turn_service.py apps/api/tests/integration/test_turn_concurrency.py apps/api/tests/integration/test_turn_transaction.py -q
```

Expected: FAIL because `TurnService` does not exist.

- [ ] **Step 4: Implement the transaction**

Convert PostgreSQL unique/CAS loss into stable `409 conversation_turn_active`. Do not catch and
retry with a queued message.

- [ ] **Step 5: Verify**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_turn_service.py apps/api/tests/integration/test_turn_concurrency.py apps/api/tests/integration/test_turn_transaction.py -q
```

Expected: all pass.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/turn_service.py aus-finops-ai-copilot/apps/api/app/services/run_event_service.py aus-finops-ai-copilot/apps/api/app/services/runtime_preconditions.py aus-finops-ai-copilot/apps/api/app/dependencies.py aus-finops-ai-copilot/apps/api/tests
git commit -m "feat: accept turns with transactional outbox"
```

### Task 8: Expose the New Conversation and Run API While Quarantining Legacy Mutations

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/routers/conversations.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/runs.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/cases.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/workflow.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/schemas/workflow.py`
- Modify: `aus-finops-ai-copilot/apps/api/tests/test_cases.py`
- Modify: `aus-finops-ai-copilot/apps/api/tests/test_workflow.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_runtime_api.py`

**Interfaces:**

```text
POST /api/v1/cases/{case_id}/conversation/start
GET  /api/v1/cases/{case_id}/conversation
POST /api/v1/conversations/{conversation_id}/turns
GET  /api/v1/runs/{run_id}
POST /api/v1/runs/{run_id}/cancel
POST /api/v1/runs/{run_id}/retry
GET  /api/v1/runs/{run_id}/events?after={cursor}
```

Start and Turn responses are `202`. `Idempotency-Key` must parse as UUID. Request bodies never
accept tenant, actor, run, or Case scope overrides.

- [ ] **Step 1: Write failing route contract tests**

Cover authentication, resource scope, idempotency header, `202`, `409`, closed legacy Case,
cross-tenant `404`, and runtime-disabled precondition.

- [ ] **Step 2: Run route tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_runtime_api.py -q
```

Expected: FAIL because routes do not exist.

- [ ] **Step 3: Add thin new routes**

Routes call Plan 01 permission dependencies and domain services only. They do not send Celery tasks
or write status directly.

- [ ] **Step 4: Quarantine old mutation routes**

`POST /cases/{id}/run-workflow` and `POST /workflow/runs/{id}/continue` return:

```json
{
  "code": "legacy_workflow_mutation_retired",
  "message": "Use the Case Conversation runtime."
}
```

with HTTP `410`. Authorized legacy GET responses include
`"record_classification": "legacy_reference"` and omit raw `state_snapshot`/error body.

- [ ] **Step 5: Verify**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_runtime_api.py apps/api/tests/test_cases.py apps/api/tests/test_workflow.py -q
```

Expected: all migrated tests pass.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/routers aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/app/schemas/workflow.py aus-finops-ai-copilot/apps/api/tests
git commit -m "feat: expose conversation runtime api"
```

### Task 9: Implement the Transactional Outbox Dispatcher

**Files:**

- Create: `aus-finops-ai-copilot/apps/worker/worker/dispatchers/__init__.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/dispatchers/outbox_dispatcher.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/runtime_config.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/celery_app.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/celery_client.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/runtime/test_outbox_dispatcher.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/integration/test_dispatcher_postgres.py`

**Interfaces:**

```python
@dataclass(frozen=True, slots=True)
class DispatchRoute:
    task_name: str
    queue_name: str
    payload_key: str


DISPATCH_ROUTES: Final[Mapping[str, DispatchRoute]] = {
    "agent.run.requested": DispatchRoute(
        task_name="worker.tasks.agent.execute_run",
        queue_name="agent_interactive",
        payload_key="run_id",
    ),
}
```

The Dispatcher reads the Outbox reference and calls:

```python
celery_app.send_task(
    route.task_name,
    kwargs={route.payload_key: str(event.reference_id)},
    queue=route.queue_name,
    task_id=str(event.outbox_event_id),
)
```

- [ ] **Step 1: Write failing Dispatcher tests**

Cover `FOR UPDATE SKIP LOCKED`, deterministic route, only `run_id` payload, duplicate dispatch after
send-before-status crash, unknown route dead letter, transient broker failure reschedule, lease
expiry, redacted errors, and tenant-fair selection.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/worker/tests/runtime/test_outbox_dispatcher.py apps/worker/tests/integration/test_dispatcher_postgres.py -q
```

Expected: FAIL because no Dispatcher exists.

- [ ] **Step 3: Implement one bounded dispatch cycle**

`dispatch_once(config, now)` leases a bounded batch, sends outside the row-lock transaction, then
marks each event dispatched using lease owner and version checks. Sending then crashing leaves a
lease that later expires and causes safe duplicate delivery.

- [ ] **Step 4: Implement the long-running command**

`python -m worker.dispatchers.outbox_dispatcher` repeats bounded cycles, handles SIGTERM, and emits
metrics without tenant/case/run IDs as labels.

- [ ] **Step 5: Disable Celery result dependence**

Remove the API result backend. Configure Agent tasks with `ignore_result=True`; tests assert no
business service calls `AsyncResult`.

- [ ] **Step 6: Verify**

Run:

```powershell
python -m pytest apps/worker/tests/runtime/test_outbox_dispatcher.py apps/worker/tests/integration/test_dispatcher_postgres.py -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/worker/worker/dispatchers aus-finops-ai-copilot/apps/worker/worker/runtime_config.py aus-finops-ai-copilot/apps/worker/worker/celery_app.py aus-finops-ai-copilot/apps/api/app/celery_client.py aus-finops-ai-copilot/apps/worker/tests
git commit -m "feat: dispatch transactional outbox events"
```

### Task 10: Select and Verify the PostgreSQL Checkpointer Dependency

**Files:**

- Create: `aus-finops-ai-copilot/scripts/langgraph/check_checkpointer_compatibility.py`
- Create: `aus-finops-ai-copilot/scripts/langgraph/checkpointer_candidates.json`
- Create: `aus-finops-ai-copilot/scripts/langgraph/setup_checkpointer.py`
- Create: `aus-finops-ai-copilot/scripts/langgraph/verify_checkpointer.py`
- Create after successful test:
  `aus-finops-ai-copilot/artifacts/evaluations/checkpointer-compatibility/YYYYMMDDTHHMMSSZ.json`
- Modify after approval: `aus-finops-ai-copilot/apps/worker/requirements.txt`
- Modify after approval: `aus-finops-ai-copilot/apps/worker/requirements.lock.txt`
- Create: `aus-finops-ai-copilot/apps/worker/tests/integration/test_postgres_checkpointer.py`

**Interfaces:**

- Consumes: locked LangGraph version from Plan 01 and a disposable `_test` PostgreSQL database.
- Produces: an approved exact Checkpointer package version and compatibility report hash.

Candidate evaluation starts with the official `AsyncPostgresSaver` package compatible with the
locked LangGraph version. An equivalent PostgreSQL Checkpointer is acceptable only if it passes the
same contract and its substitution is recorded in the compatibility report and ADR.

Use a dedicated `langgraph_checkpoint` PostgreSQL schema. The setup identity may create/upgrade its
tables; the Agent Worker receives read/write access to that schema; API, Dispatcher, frontend, and
ordinary ingestion processes receive no checkpoint-table access. Compatibility testing must prove
that the selected saver respects the configured `search_path` and cannot read tenant business
tables through its checkpoint connection.

- [ ] **Step 1: Write failing compatibility assertions**

Test setup idempotency, `thread_id=run_id`, checkpoint persistence across process/connection restart,
two-node crash resume without rerunning the completed node, interrupt/resume on the same thread,
isolation between two Run IDs, schema/search-path confinement, and negative business-table access.

- [ ] **Step 2: Run tests to verify the dependency is absent or incompatible**

Run:

```powershell
python -m pytest apps/worker/tests/integration/test_postgres_checkpointer.py -q
```

Expected: FAIL until a candidate Checkpointer dependency is installed in the isolated test
environment.

- [ ] **Step 3: Implement and execute the compatibility runner**

The runner reads candidate versions with official evidence URLs, tests each in an isolated Python
3.12 environment against the locked LangGraph version, writes the timestamped report, and records
no database credentials.

Run:

```powershell
python scripts/langgraph/check_checkpointer_compatibility.py --candidate all --write-report
```

Expected: at least one candidate passes all checkpoint, crash, interrupt, and isolation checks.

- [ ] **Step 4: User approval checkpoint**

Present exact package versions, official evidence, test output, and report hash. Do not modify the
Worker lock or proceed if no candidate fully passes.

- [ ] **Step 5: Lock the approved dependency**

Regenerate the Worker Linux Python 3.12 lock using Plan 01's dependency-lock procedure and rerun
`pip check`.

- [ ] **Step 6: Implement idempotent setup and least-privilege verification**

`setup_checkpointer.py` runs only with the setup identity and may be executed repeatedly.
`verify_checkpointer.py` connects as the Worker identity, performs write/read/delete against a
temporary Run checkpoint, and proves a business-table `SELECT` is denied on that connection.

- [ ] **Step 7: Verify**

Run:

```powershell
python -m pytest apps/worker/tests/integration/test_postgres_checkpointer.py -q
```

Expected: PASS with PostgreSQL; `InMemorySaver` is not used.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/scripts/langgraph aus-finops-ai-copilot/artifacts/evaluations/checkpointer-compatibility aus-finops-ai-copilot/apps/worker/requirements.txt aus-finops-ai-copilot/apps/worker/requirements.lock.txt aus-finops-ai-copilot/apps/worker/tests/integration/test_postgres_checkpointer.py
git commit -m "build: lock verified postgres checkpointer"
```

### Task 11: Build the Leased Agent Worker Shell and Operation Idempotency

**Files:**

- Create: `aus-finops-ai-copilot/apps/worker/worker/runtime/__init__.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/runtime/run_loader.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/runtime/run_lease.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/runtime/run_operations.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/runtime/checkpointer.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/runtime/executor.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/tasks/agent.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/run_lifecycle_service.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/tasks/workflow.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/celery_app.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/runtime/test_run_lease.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/runtime/test_run_operations.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/runtime/test_agent_task.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_run_lifecycle.py`

**Interfaces:**

```python
class RunLeaseService:
    async def claim(
        self, *, run_id: UUID, worker_id: str, now: datetime
    ) -> ClaimedRun | ClaimRejected:
        raise NotImplementedError

    async def heartbeat(
        self, *, run_id: UUID, worker_id: str, expected_version: int, now: datetime
    ) -> ClaimedRun:
        raise NotImplementedError


class RunOperationService:
    async def execute_once(
        self,
        *,
        run_id: UUID,
        node_id: str,
        operation_key: str,
        operation: Callable[[], Awaitable[DomainResultRef]],
    ) -> DomainResultRef:
        raise NotImplementedError


class RunLifecycleService:
    async def mark_running(self, *, claimed_run: ClaimedRun) -> ClaimedRun:
        raise NotImplementedError

    async def complete(
        self, *, claimed_run: ClaimedRun, terminal_result: DomainResultRef
    ) -> RunControlResponse:
        raise NotImplementedError

    async def fail(
        self, *, claimed_run: ClaimedRun, error_code: str
    ) -> RunControlResponse:
        raise NotImplementedError

    async def mark_resource_limit(
        self, *, claimed_run: ClaimedRun, budget_snapshot: DomainResultRef
    ) -> RunControlResponse:
        raise NotImplementedError
```

- [ ] **Step 1: Write failing lease tests**

Cover first claim, duplicate task with terminal Run, duplicate task with valid other lease,
heartbeat owner/version mismatch, tenant/Case mismatch, expired lease not self-recovered without
Watchdog decision, and Kill Switch.

- [ ] **Step 2: Write failing operation idempotency tests**

Run the same operation twice and assert one domain callback and the same result reference. Simulate
crash after domain commit but before checkpoint, replay, and assert no duplicate callback.

Write lifecycle tests proving:

- `leased → running` appends `run_started`;
- completion updates Run and Turn, sets `terminal_run_id`, clears
  `conversations.active_turn_id`, releases the lease, and appends `run_completed` atomically;
- failure/resource limit performs the corresponding terminal Turn/Run update and lock release;
- awaiting-human does not clear the active Turn;
- CAS loss rolls back the event/audit and cannot release another Run's lock.

- [ ] **Step 3: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/worker/tests/runtime/test_run_lease.py apps/worker/tests/runtime/test_run_operations.py apps/worker/tests/runtime/test_agent_task.py apps/api/tests/runtime/test_run_lifecycle.py -q
```

Expected: FAIL because the runtime Worker shell does not exist.

- [ ] **Step 4: Implement trusted Run loading and leasing**

The task signature is:

```python
@celery_app.task(
    bind=True,
    name="worker.tasks.agent.execute_run",
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
)
def execute_run(self: Task, run_id: str) -> None:
    asyncio.run(execute_run_async(run_id=UUID(run_id), worker_id=worker_identity()))
```

It loads tenant/Case/Turn/actor from PostgreSQL and revalidates active membership/permission before
claiming.

- [ ] **Step 5: Implement checkpoint and operation boundaries**

Use `thread_id=str(run_id)`. Commit domain operation through `RunOperationService`, then allow the
Graph Checkpointer to persist the node boundary. Replay reads the completed operation result.

- [ ] **Step 6: Implement atomic Run finalization**

`RunLifecycleService` owns terminal Run/Turn/Conversation transitions. Worker code never assigns
these ORM fields directly.

- [ ] **Step 7: Install a fail-closed production graph adapter**

`GraphRuntimeNotEnabled.execute()` records error code `agent_graph_not_enabled`, never invokes the
legacy Graph, and cannot be enabled by request input. Integration enablement waits for Plan 05.

- [ ] **Step 8: Stop registering the legacy mutation task**

Keep its source for legacy reference, but `celery_app` no longer imports/registers
`execute_complaint_workflow`.

- [ ] **Step 9: Verify**

Run:

```powershell
python -m pytest apps/worker/tests/runtime/test_run_lease.py apps/worker/tests/runtime/test_run_operations.py apps/worker/tests/runtime/test_agent_task.py apps/api/tests/runtime/test_run_lifecycle.py -q
```

Expected: all pass.

- [ ] **Step 10: Commit**

```powershell
git add aus-finops-ai-copilot/apps/worker/worker/runtime aus-finops-ai-copilot/apps/worker/worker/tasks aus-finops-ai-copilot/apps/worker/worker/celery_app.py aus-finops-ai-copilot/apps/api/app/services/run_lifecycle_service.py aus-finops-ai-copilot/apps/worker/tests aus-finops-ai-copilot/apps/api/tests/runtime/test_run_lifecycle.py
git commit -m "feat: add leased idempotent agent worker"
```

### Task 12: Implement Cancellation, Controlled Retry, Interrupt, and Resume

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/services/run_control_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/interrupt_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/domain/runtime/retry_policy.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/runs.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/runtime/executor.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_run_control.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_interrupt_service.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/integration/test_interrupt_resume.py`

**Interfaces:**

```python
class RunControlService:
    async def request_cancel(
        self, *, actor: AuthorizedActor, run_id: UUID
    ) -> RunControlResponse:
        raise NotImplementedError

    async def retry_terminal_run(
        self,
        *,
        actor: AuthorizedActor,
        run_id: UUID,
        client_request_id: UUID,
    ) -> TurnAcceptedResponse:
        raise NotImplementedError


class InterruptService:
    async def open_interrupt(
        self, *, run: ClaimedRun, request: OpenInterruptRequest
    ) -> RuntimeInterruptRef:
        raise NotImplementedError

    async def resume_after_domain_resolution(
        self,
        *,
        actor: AuthorizedActor,
        interrupt_id: UUID,
        resolution: DomainResultRef,
    ) -> UUID:
        raise NotImplementedError
```

- [ ] **Step 1: Write failing cancellation tests**

Cover queued immediate cancellation, running cooperative cancellation, awaiting-human immediate
cancellation, cancellation during domain commit, repeated request idempotency, lock release only at
terminal cancellation, and no Celery force revoke/terminate.

- [ ] **Step 2: Write failing retry tests**

Cover retryable error code, non-retryable error, attempt increment, same Turn/new Run, same
Conversation lock reacquisition, duplicate retry ID, stale Case version, and new Outbox key.

- [ ] **Step 3: Write failing interrupt/resume tests**

Cover checkpoint before awaiting-human, Worker release, active Turn retained, one open interrupt,
domain resolution reference only, same Run/thread resume, unauthorized generic payload rejection,
and terminal cancellation.

- [ ] **Step 4: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_run_control.py apps/api/tests/runtime/test_interrupt_service.py apps/worker/tests/integration/test_interrupt_resume.py -q
```

Expected: FAIL because control services do not exist.

- [ ] **Step 5: Implement cancellation and retry state transactions**

Queued/awaiting-human cancellation can finalize synchronously. Running cancellation changes
Run/Turn to `cancelling`; `CancellationProbe` finalizes at the next safe boundary.

Retry creates attempt `previous.attempt_no + 1`, checkpoint thread equal to the new Run ID, a
`run_queued` event, and Outbox in one transaction. It never overwrites the failed attempt.

- [ ] **Step 6: Implement interrupt and same-Run resume**

After a domain Review Task is committed, persist the checkpoint/interrupt, transition
`running → interrupted → awaiting_human`, and release the lease. Resolution transitions the same
Run `awaiting_human → queued` and writes a new dispatch Outbox generation.

- [ ] **Step 7: Verify**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_run_control.py apps/api/tests/runtime/test_interrupt_service.py apps/worker/tests/integration/test_interrupt_resume.py -q
```

Expected: all pass.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/run_control_service.py aus-finops-ai-copilot/apps/api/app/services/interrupt_service.py aus-finops-ai-copilot/apps/api/app/domain/runtime/retry_policy.py aus-finops-ai-copilot/apps/api/app/routers/runs.py aus-finops-ai-copilot/apps/worker/worker/runtime/executor.py aus-finops-ai-copilot/apps/api/tests aus-finops-ai-copilot/apps/worker/tests
git commit -m "feat: control run cancellation retry and resume"
```

### Task 13: Implement Persistent Business Events and SSE Reconnection

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/schemas/run_events.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/run_event_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/sse_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/runs.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_run_event_schema.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_sse_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_sse_reconnect.py`

**Interfaces:**

```python
class RunEventType(StrEnum):
    RUN_QUEUED = "run_queued"
    RUN_STARTED = "run_started"
    AGENT_STEP_STARTED = "agent_step_started"
    AGENT_STEP_COMPLETED = "agent_step_completed"
    DRAFT_VERSION_CREATED = "draft_version_created"
    COMPLIANCE_COMPLETED = "compliance_completed"
    HUMAN_REVIEW_REQUIRED = "human_review_required"
    RUN_CANCELLING = "run_cancelling"
    RUN_CANCELLED = "run_cancelled"
    RUN_FAILED = "run_failed"
    RUN_COMPLETED = "run_completed"


class SseService:
    async def stream(
        self,
        *,
        actor: AuthorizedActor,
        run_id: UUID,
        after: int,
    ) -> AsyncIterator[ServerSentEvent]:
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class ServerSentEvent:
    event_id: int
    event_type: RunEventType
    data_json: str

    def encode(self) -> bytes:
        return (
            f"id: {self.event_id}\n"
            f"event: {self.event_type.value}\n"
            f"data: {self.data_json}\n\n"
        ).encode("utf-8")
```

Each event type has a dedicated Pydantic payload schema. Unknown fields are forbidden.

- [ ] **Step 1: Write failing event schema tests**

Test allowed summaries and reject prompt, raw query/tool output, stack trace, secret, raw document,
raw complaint, vector, hidden reasoning, and unknown event types.

- [ ] **Step 2: Write failing reconnect tests**

Insert events 1–5, disconnect after cursor 3, reconnect with query `after=3` and
`Last-Event-ID: 3`, and assert only 4–5 are delivered once in order. Test cross-tenant/unauthorized
Run denial and terminal stream close.

- [ ] **Step 3: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_run_event_schema.py apps/api/tests/runtime/test_sse_service.py apps/api/tests/integration/test_sse_reconnect.py -q
```

Expected: FAIL because SSE service does not exist.

- [ ] **Step 4: Implement event validation and append**

`RunEventService.append()` validates payload, writes immutable event inside the caller's transaction,
and returns its numeric cursor. Event keys such as
`run:{run_id}:status:{version}:{target_status}` make replay idempotent.

- [ ] **Step 5: Implement SSE streaming**

Use authorized PostgreSQL cursor reads as truth. A periodic `: keepalive` comment contains no data.
The stream closes after the terminal event is delivered. Disconnect cancellation affects only the
HTTP generator.

- [ ] **Step 6: Verify**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_run_event_schema.py apps/api/tests/runtime/test_sse_service.py apps/api/tests/integration/test_sse_reconnect.py -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/schemas/run_events.py aus-finops-ai-copilot/apps/api/app/services/run_event_service.py aus-finops-ai-copilot/apps/api/app/services/sse_service.py aus-finops-ai-copilot/apps/api/app/routers/runs.py aus-finops-ai-copilot/apps/api/tests
git commit -m "feat: stream durable run events"
```

### Task 14: Block AI-Relevant Mutations During an Active Turn

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/services/conversation_lock_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/case_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/document_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/case_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runtime/test_conversation_lock.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_active_turn_mutation_lock.py`

**Interfaces:**

```python
class CaseMutationKind(StrEnum):
    AI_RELEVANT_FIELD = "ai_relevant_field"
    ATTACHMENT_MEMBERSHIP = "attachment_membership"
    READ_ONLY = "read_only"


class ConversationLockService:
    async def require_mutation_allowed(
        self,
        *,
        actor: AuthorizedActor,
        case_id: UUID,
        mutation_kind: CaseMutationKind,
    ) -> None:
        raise NotImplementedError
```

AI-relevant Case fields are complaint text/channel, product area, customer reference,
vulnerability/hardship flags, priority, and metadata used by Agent projections. Attachment upload,
attach, detach, replace, and delete are membership mutations. Reads/downloads remain allowed.

- [x] **Step 1: Write failing mutation matrix tests**

Test each field/mutation under no Turn, accepted/running/cancelling Turn, awaiting-human Run,
terminal Turn, same/different Case, read/download, and background actor.

- [x] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_conversation_lock.py apps/api/tests/integration/test_active_turn_mutation_lock.py -q
```

Expected: FAIL because current services do not check Conversation lock.

- [x] **Step 3: Implement deterministic lock checks**

Checks occur in Domain Services in the same transaction as mutation. A route-only check is
insufficient. Background operations also require Case version CAS.

- [ ] **Step 4: Verify**

Run:

```powershell
python -m pytest apps/api/tests/runtime/test_conversation_lock.py apps/api/tests/integration/test_active_turn_mutation_lock.py apps/api/tests/test_cases.py -q
```

Expected: all pass.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/services/conversation_lock_service.py aus-finops-ai-copilot/apps/api/app/services/case_service.py aus-finops-ai-copilot/apps/api/app/services/document_service.py aus-finops-ai-copilot/apps/api/app/repositories/case_repository.py aus-finops-ai-copilot/apps/api/tests
git commit -m "feat: lock case mutations during active turns"
```

### Task 15: Add Heartbeats, Watchdog Recovery, and Crash Classification

**Files:**

- Create: `aus-finops-ai-copilot/apps/worker/worker/watchdogs/__init__.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/watchdogs/run_watchdog.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/runtime/recovery_policy.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/runtime/executor.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/support/__init__.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/support/two_node_checkpoint_graph.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/runtime/test_recovery_policy.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/integration/test_worker_crash_recovery.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/integration/test_watchdog.py`

**Interfaces:**

```python
class RecoveryDecision(StrEnum):
    REDISPATCH_SAME_RUN = "redispatch_same_run"
    FAIL_UNRECOVERABLE = "fail_unrecoverable"
    WAIT_FOR_ACTIVE_LEASE = "wait_for_active_lease"


class RecoveryPolicy:
    async def decide(
        self, *, run: AgentRun, checkpoint: CheckpointSummary | None
    ) -> RecoveryDecision:
        raise NotImplementedError
```

- [ ] **Step 1: Write failing recovery matrix tests**

Cover valid lease, expired before any node, expired with checkpoint at completed idempotent node,
expired with incomplete non-idempotent operation, awaiting-human, cancelling, terminal, and missing
checkpoint.

- [ ] **Step 2: Write failing process-crash test**

Use a deterministic two-node test Graph. Node 1 commits an idempotent domain reference and
checkpoint; terminate the Worker before node 2. Expire the lease, run Watchdog, dispatch the same
`run_id`, and assert node 1 is not duplicated and node 2 completes.

The deterministic Graph lives only under `apps/worker/tests/support`; production settings cannot
select it. Process tests start a dedicated test command that imports this adapter explicitly, so a
test double is never presented as the business Agent Graph.

- [ ] **Step 3: Run tests to verify failure**

Run:

```powershell
python -m pytest apps/worker/tests/runtime/test_recovery_policy.py apps/worker/tests/integration/test_worker_crash_recovery.py apps/worker/tests/integration/test_watchdog.py -q
```

Expected: FAIL because Watchdog/recovery do not exist.

- [ ] **Step 4: Implement heartbeat loop**

Heartbeat updates require lease owner and version. Losing the lease stops further Graph execution
at the next boundary and records no raw exception.

- [ ] **Step 5: Implement Watchdog**

`python -m worker.watchdogs.run_watchdog` leases expired-Run candidates, inspects checkpoint and
operation state, and either creates a same-Run redispatch Outbox event or fails the Run with a stable
code. It never creates a new Run attempt automatically.

- [ ] **Step 6: Verify**

Run:

```powershell
python -m pytest apps/worker/tests/runtime/test_recovery_policy.py apps/worker/tests/integration/test_worker_crash_recovery.py apps/worker/tests/integration/test_watchdog.py -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/worker/worker/watchdogs aus-finops-ai-copilot/apps/worker/worker/runtime aus-finops-ai-copilot/apps/worker/tests
git commit -m "feat: recover expired run leases from checkpoints"
```

### Task 16: Calibrate Reliability Configuration and Queue Separation

**Files:**

- Create: `aus-finops-ai-copilot/scripts/runtime/calibrate_reliability.py`
- Create: `aus-finops-ai-copilot/scripts/runtime/reliability_candidates.json`
- Create after execution:
  `aus-finops-ai-copilot/artifacts/evaluations/runtime-reliability/YYYYMMDDTHHMMSSZ.json`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/runtime_configuration.py`
- Modify: `aus-finops-ai-copilot/docker-compose.yml`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/celery_app.py`
- Create: `aus-finops-ai-copilot/tests/infrastructure/test_runtime_process_contract.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/integration/test_tenant_fair_dispatch.py`

**Interfaces:**

The Plan 01 versioned configuration key is `runtime.reliability`. Its schema has no implicit
defaults:

```python
class RuntimeReliabilityConfig(BaseModel):
    outbox_batch_size: PositiveInt
    dispatcher_lease_seconds: PositiveInt
    run_lease_seconds: PositiveInt
    heartbeat_seconds: PositiveInt
    watchdog_scan_seconds: PositiveInt
    sse_poll_milliseconds: PositiveInt
    sse_keepalive_seconds: PositiveInt
    max_transient_retries: NonNegativeInt
    retry_backoff_base_seconds: PositiveInt
    retry_backoff_cap_seconds: PositiveInt
    max_message_bytes: PositiveInt
```

Validation requires heartbeat `< run_lease / 3`, dispatcher lease greater than one measured send
timeout, and backoff cap greater than or equal to base. Per-tenant concurrency quota and Worker
counts remain unactivated until Plan 09 capacity/UAT; Dispatcher round-robin prevents one tenant
from monopolizing each batch.

**Candidate sweep:**

```text
heartbeat_seconds:          5, 10, 15
run_lease_seconds:         30, 60, 90
dispatcher_lease_seconds:  15, 30, 60
watchdog_scan_seconds:      5, 10, 30
sse_poll_milliseconds:    100, 250, 500
sse_keepalive_seconds:     10, 15, 30
max_transient_retries:      2, 3, 4
backoff_base_seconds:       1, 2, 5
backoff_cap_seconds:       30, 60, 120
max_message_bytes:      16384, 32768, 65536
```

These are experiment candidates, not accepted defaults or production SLOs.

- [ ] **Step 1: Write failing configuration/process tests**

Assert absent config keeps runtime disabled, invalid timing relationships fail validation, clients
cannot submit priority, Compose defines separate `outbox-dispatcher`, `run-watchdog`,
`agent-interactive-worker`, and `agent-background-worker`, and only the interactive worker consumes
`agent_interactive`.

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
python -m pytest tests/infrastructure/test_runtime_process_contract.py apps/worker/tests/integration/test_tenant_fair_dispatch.py -q
```

Expected: FAIL because processes/configuration are not defined.

- [ ] **Step 3: Implement the calibration runner**

Generate a deterministic pairwise covering array with seed `20260729`, then add minimum/maximum
boundary cases for every parameter. For every scheduled candidate, record dispatch throughput,
duplicate absorption, heartbeat write overhead, crash detection/recovery time, SSE reconnect
correctness, idle DB polling load, and message validation cost. Do not run the full Cartesian
product and do not derive a business SLO.

- [ ] **Step 4: Add Compose process separation**

All processes use the Worker image but distinct commands/credentials/queues. Do not set a fixed
production Worker count or autoscaling threshold.

- [ ] **Step 5: Execute the development experiment**

Run:

```powershell
python scripts/runtime/calibrate_reliability.py --candidates scripts/runtime/reliability_candidates.json --write-report
```

Expected: a report comparing every valid candidate and identifying correctness failures.

- [ ] **Step 6: User approval checkpoint**

Present candidate results and recommended development configuration. Only explicit approval creates
and activates the `runtime.reliability` configuration version.

- [ ] **Step 7: Verify selected configuration and process contracts**

Run:

```powershell
python -m pytest tests/infrastructure/test_runtime_process_contract.py apps/worker/tests/integration/test_tenant_fair_dispatch.py -q
```

Expected: all pass with the approved configuration.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/scripts/runtime aus-finops-ai-copilot/artifacts/evaluations/runtime-reliability aus-finops-ai-copilot/apps/api/app/schemas/runtime_configuration.py aus-finops-ai-copilot/docker-compose.yml aus-finops-ai-copilot/apps/worker/worker/celery_app.py aus-finops-ai-copilot/tests/infrastructure aus-finops-ai-copilot/apps/worker/tests
git commit -m "build: calibrate reliable runtime processes"
```

### Task 17: Execute the Plan 02 Reliability Gate and Record the ADR

**Files:**

- Create: `aus-finops-ai-copilot/docs/adr/007-conversation-run-outbox-runtime.md`
- Modify: `aus-finops-ai-copilot/READING_GUIDE.md`
- Modify: `aus-finops-ai-copilot/README.md`
- Modify: `aus-finops-ai-copilot/docs/runbooks/local-development.md`
- Create: `aus-finops-ai-copilot/docs/runbooks/runtime-recovery.md`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan-02-conversation-runtime.md`

**Interfaces:**

- Consumes: all Plan 02 tasks and Plan 01 validation.
- Produces: auditable architecture/validation evidence required before Plan 03.

- [ ] **Step 1: Write ADR 007**

Record Conversation/Turn/Run/Celery distinctions, one-active-Turn enforcement, Outbox delivery,
same-Run checkpoint recovery, new-attempt retry, global SSE cursor, encrypted messages, legacy
quarantine, and rejected alternatives: direct Celery send, Celery result truth, one Run per crash,
in-memory events, `thread_id=conversation_id`, and adapting the legacy Graph as target.

- [ ] **Step 2: Run source safety scans**

Run:

```powershell
rg -n "execute_complaint_workflow|celery_client.send_task|case_id.*run_id.*tenant_id.*user_id" apps/api/app apps/worker/worker
rg -n "InMemorySaver|thread_id.*conversation|AsyncResult|result_backend" apps/api/app apps/worker/worker
rg -n "complaint_text|prompt|tool_output|chain_of_thought|state_snapshot|str\\(exc\\)" apps/api/app/models/conversation.py apps/api/app/models/runtime.py apps/api/app/services/sse_service.py apps/worker/worker/runtime
```

Expected:

- legacy task appears only in quarantined source and is unregistered;
- no active API direct-send path;
- no Conversation ID used as checkpoint thread;
- no Celery result used as business state;
- no forbidden raw fields in checkpoint/SSE/runtime persistence.

- [ ] **Step 3: Run unit/static gates**

Run:

```powershell
python -m pytest -m "not integration and not docker" -q
python -m ruff check apps/api/app apps/api/tests apps/worker/worker apps/worker/tests packages scripts
python -m mypy apps/api/app apps/worker/worker packages
```

Expected: all pass.

- [ ] **Step 4: Run PostgreSQL reliability integration gates**

Run:

```powershell
python -m pytest -m postgres -q
```

Expected: active-Turn race, transaction rollback, append-only messages/events, Outbox duplicate,
lease, interrupt/resume, cancellation, retry, Watchdog, and checkpoint crash recovery all pass.

- [ ] **Step 5: Run process-level fault injection**

Run:

```powershell
docker compose up -d db redis api outbox-dispatcher run-watchdog agent-interactive-worker
python -m pytest apps/worker/tests/integration/test_worker_crash_recovery.py apps/worker/tests/integration/test_watchdog.py apps/api/tests/integration/test_sse_reconnect.py -q
```

Expected: killing the Worker resumes the same Run from checkpoint, duplicate Celery delivery creates
no duplicate operation, and SSE reconnect returns every missed event in order.

- [ ] **Step 6: Record the regression matrix**

The validation artifact records actual output for:

| Scenario | Expected |
|---|---|
| two simultaneous messages in one Conversation | one `202`, one `409` |
| simultaneous Turns in different Cases | both accepted |
| duplicate `Idempotency-Key` | same Turn/Run IDs |
| broker unavailable after API commit | Turn/Run/Outbox retained; later dispatch succeeds |
| Dispatcher crashes after send | duplicate task absorbed |
| Worker receives wrong/unknown Run | fail closed |
| Worker crashes after node commit/checkpoint | same Run resumes |
| Worker crashes after domain commit before checkpoint | operation replay returns same result |
| active Turn Case/attachment mutation | blocked |
| authorized read/download during active Turn | allowed |
| interrupt awaiting human | Worker released; Turn remains locked |
| resume after domain resolution | same Run/thread continues |
| cooperative cancellation | terminal cancellation releases Turn |
| retryable terminal failure | same Turn, new attempt |
| non-retryable failure | retry denied |
| SSE disconnect/reconnect | no lost or duplicate persisted event |
| closed legacy Case | read-only; no Conversation created |
| old workflow trigger/continue | `410 Gone` |

- [ ] **Step 7: Document explicit remaining disabled features**

State that attachment readiness is supplied by Plan 03, the active six-Agent Graph by Plan 05,
Draft/compliance interrupts by Plan 06, and UI streaming by Plan 08. Passing runtime tests do not
mean those business features exist.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/docs/adr/007-conversation-run-outbox-runtime.md aus-finops-ai-copilot/READING_GUIDE.md aus-finops-ai-copilot/README.md aus-finops-ai-copilot/docs/runbooks aus-finops-ai-copilot/artifacts/validation/plan-02-conversation-runtime.md
git commit -m "docs: validate conversation reliable runtime"
```

## Plan 02 Exit Criteria

Plan 02 is complete only when actual evidence proves:

- new Cases receive exactly one Conversation and open legacy Cases lazily receive one;
- closed legacy Cases remain read-only without a new Conversation;
- messages and summaries are encrypted append-only records with stable source fingerprints;
- one Conversation cannot accept two active Turns, while different Cases remain parallel;
- Message, Turn, Run, Outbox, initial event, and audit commit or roll back together;
- duplicate request IDs return the original Turn/Run rather than creating another;
- API and domain services never send interactive Celery tasks directly;
- Dispatcher sends only `run_id` and tolerates send-before-status crash;
- Run status, not Celery result, is business truth;
- Agent Worker reloads trusted scope from PostgreSQL and claims a versioned lease;
- duplicate task delivery cannot duplicate a domain operation;
- PostgreSQL Checkpointer persists state with `thread_id=run_id`;
- Worker crash resumes the same Run from checkpoint;
- unrecoverable technical retry creates a new Run attempt under the same Turn;
- interrupt releases Worker capacity while retaining the active Turn lock;
- cancellation is cooperative and releases the lock only at terminal cancellation;
- active Turn blocks AI-relevant mutations but permits authorized reads/downloads;
- SSE uses durable business events and cursor reconnect without hidden/raw content;
- Watchdog uses checkpoint/idempotency evidence and never silently invents a new attempt;
- exact reliability timing is backed by an approved versioned experiment report;
- legacy workflow mutations are retired and old records are explicitly `legacy_reference`;
- the six-Agent Graph and attachment preconditions remain fail-closed until their owning plans.

## Explicit Deferrals

- attachment parse/index readiness, file limits, and Evidence Ledger belong to Plan 03;
- policy knowledge, Milvus retrieval, reranking, and Retrieval Bundles belong to Plan 04;
- Supervisor planning, six Agent nodes, Context Builder, Tool Gateway, Agent budgets, and real
  Graph enablement belong to Plan 05;
- Draft/Citation/Compliance domain tasks and approval/export gates belong to Plan 06;
- historical experience background workflows belong to Plan 07;
- browser EventSource/fetch-stream integration and input disabling belong to Plan 08;
- Worker counts, autoscaling thresholds, performance SLO, business quality thresholds, retention,
  and default tenant quotas require Plan 09 capacity/UAT;
- production identity keys/KMS, production PostgreSQL/Redis topology, deployment cutover, and
  rollback topology require a separate production deployment design.

## Self-Review Checklist

- [x] User confirmed all six implementation decisions in this plan on 2026-07-29.
- [ ] Every state has an explicit legal transition map and terminal behavior.
- [ ] Every transaction lists all records that commit together.
- [ ] Every asynchronous delivery path accepts duplicate delivery.
- [ ] Celery payload for Agent work contains only `run_id`.
- [ ] Same-Run crash recovery and new-attempt terminal retry are not conflated.
- [ ] Checkpointer state contains references only and uses `thread_id=run_id`.
- [ ] No LangGraph Store dependency was introduced.
- [ ] Awaiting-human retains the active Turn lock and releases Worker capacity.
- [ ] Cancellation never force-kills a committing domain transaction.
- [ ] SSE events are durable, schema-bound, reconnectable, and free of hidden/raw content.
- [ ] Active Turn mutation checks live in Domain Services, not just routes/UI.
- [ ] Legacy Runs and outputs remain read-only and are not promoted to new truth.
- [ ] Unconfirmed timing, quota, pool, retention, and SLO values are experiments or deferrals, not
      defaults.
- [ ] Runtime feature enablement remains blocked until attachment preconditions and six-Agent Graph
      exist.
