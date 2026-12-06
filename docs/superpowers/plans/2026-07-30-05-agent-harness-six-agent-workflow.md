# Agent Harness and Six-Agent Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

Repository collaboration rules override the recommendation above: do not use subagents unless the
user explicitly approves them. Do not begin execution until the user has approved this plan, all
nine plans, and the final cross-plan review.

**Goal:** Replace the legacy monolithic complaint graph with a fail-closed Harness and six
separately contracted Agents that execute a validated bounded plan through trusted contexts,
domain-scoped tools, approved models, deterministic budgets, and PostgreSQL-backed checkpoints.

**Architecture:** One leased Agent Worker executes one statically compiled LangGraph per Run with
`thread_id=run_id`. The six Agents are typed Python components invoked by named graph nodes—not
separate services, free-text A2A peers, or independent Celery tasks—and each receives a distinct
Context projection, Tool Gateway allowlist, model policy, and output schema. PostgreSQL remains
business and audit truth; checkpoints keep reference-only technical state; all domain changes pass
through Plan 03/04 services or the Plan 06 ports. Per the user's confirmed option A, Plan 05 builds
and verifies the complete Harness and graph but keeps user-facing execution disabled until Plan 06
provides real Draft/Citation/Compliance services and the combined activation gate passes.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 async, Alembic, PostgreSQL 16,
LangGraph with the Plan 02 approved PostgreSQL Checkpointer, LangChain provider adapters behind a
Model Gateway, Celery/Redis, Plan 01 configuration/audit/Kill Switch, Plan 02 reliable runtime and
SSE, Plan 03 Evidence/File services, Plan 04 Milvus retrieval/Bundle hydration, pytest,
pytest-asyncio, and Docker Compose.

## Global Constraints

- Run Python, Alembic, Docker, npm, and test commands from `aus-finops-ai-copilot/` unless a task
  explicitly says otherwise. Run Git commands whose pathspec starts with `aus-finops-ai-copilot/`
  from the workspace root; switch directories explicitly instead of relying on an implicit cwd.
- Plans 01–04 are mandatory dependencies. Reuse their `AuthorizedActor`, permission policy,
  versioned configuration, Audit Service, Kill Switch, Conversation/Turn/Run/Outbox runtime,
  PostgreSQL Checkpointer, operation idempotency, cancellation, Evidence Service, attachment
  readiness/full-source records, domain Retrieval Services, Retrieval Bundles, and Context
  hydration. Do not create competing state machines or persistence.
- The system has exactly six Agents: Supervisor, Case Facts, Policy, Case Q&A, Draft, and
  Compliance. Input Router, Context Builder, Tool Gateway, Model Gateway, Evidence Service,
  Retrieval Service, Checkpointer, Reranker, and Workers are not Agents.
- Macro execution is Plan-and-Execute over a code-owned node/edge allowlist. Only nodes that need
  retrieval or additional information may use a bounded ReAct-style tool loop.
- Agents exchange structured references through Run State and domain objects. They do not send
  free-text A2A messages, create Agents, invent tools, alter graph edges, skip Compliance, approve
  content, or change deterministic risk rules.
- A Case has one long-lived primary Conversation and one active Turn. No message queue is added.
  Different Cases remain parallel.
- `AgentGraphState` and checkpoints contain IDs, versions, hashes, budget/plan/interrupt references,
  counters, and process state only. They never contain Case/message/document text, prompts, tool
  payloads, model output, vectors, hidden reasoning, secrets, or serialized domain objects.
- Domain State is changed only through a Domain Service. LangGraph nodes, Agents, Model Gateway,
  Tool Gateway, and Workers do not execute arbitrary SQL or directly update Evidence, Draft,
  Finding, approval, policy, or retrieval tables.
- Every tool call passes through Tool Gateway. Scope is injected from trusted Run Context;
  model-supplied tenant/Case/Run/actor/scope/filter/Collection values are absent or ignored.
- No Agent receives arbitrary SQL, filesystem, HTTP, MCP, or unscoped vector-search capability.
  MCP remains optional future adapter infrastructure behind Tool Gateway, not an authorization or
  A2A mechanism.
- Case Facts first execution covers all current Case fields and all ready attachment source
  versions in bounded batches. It is never replaced by Top-K RAG. Later executions use persisted
  scan coverage for new/reprocessed sources; targeted checks search only the current Case.
- Policy Agent receives structured facts/issues/dates, not raw Case attachment instructions. It
  uses Plan 04 tenant-policy and official-policy services, at most two retrieval Attempts per issue,
  and emits a typed policy gap after exhaustion.
- Q&A is read-only. Draft and Q&A experience tools remain unregistered until Plan 07. Facts and
  Policy never receive experience tools.
- Draft and Compliance Agent contracts and graph nodes are implemented in Plan 05, but deployed
  Plan 05 adapters return `CAPABILITY_NOT_ACTIVE`. No fake Draft, Citation, Finding, approval, or
  Compliance pass is created. Plan 06 replaces those adapters and owns the activation mechanism;
  Plan 09 owns final controlled development enablement after evidence review.
- Any Draft creation/change must route to Compliance. Draft/Compliance repair is limited to two
  rounds. Critical/hard safety findings and unresolved regulatory conflicts never become repair
  success or model override.
- Context is an ephemeral per-call projection: role system contract, current request, deterministic
  state, trusted encrypted summary, recent complete Turns, authorized domain references, and
  rehydrated PostgreSQL text. Untrusted content is explicitly separated from instructions.
- Conversation summaries are schema-constrained, source-linked, encrypted, append-only, and unable
  to change Evidence status, permissions, approval, or hard rules.
- All model calls use Model Gateway. Primary/fallback choices must be pre-approved, versioned per
  Agent, auditable, and compatible with data handling/region requirements. If all approved models
  fail, the node fails safely; it never bypasses Compliance or uses an unapproved provider.
- Exact LLM models and each Agent's token/call/tool/node/wall-time limits are not selected in this
  plan. Candidate configurations require contract, quality, latency, cost, and hard-security
  evaluation plus user/UAT approval before activation.
- Platform budgets are deterministic code-enforced upper bounds; tenant settings may be stricter
  but never looser. Policy Attempts and Draft repair retain their already confirmed maximum of two.
- Model schema failure permits at most one correction retry for that node. Transient provider/tool
  retries are finite and configuration-driven. Business conflicts are not blindly retried.
- `InMemorySaver` may be injected only by isolated local unit tests. Development integration,
  crash, interrupt, and deployed runtime paths use the Plan 02 PostgreSQL Checkpointer.
- Hidden chain-of-thought is neither requested nor stored. Prompts ask only for structured decisions,
  concise reason codes, citations, and user-visible explanations.
- Ordinary logs, metrics, SSE, audits, traces, checkpoints, context manifests, tool/model invocation
  rows, and Run State never contain prompts, raw/re-written retrieval queries, source text, full
  tool results, model responses, filenames, vectors, secrets, or unnecessary PII.
- Cooperative cancellation is checked before/after every node, model call, and tool call, but never
  force-kills an in-flight domain transaction. Worker crash recovery reuses the same Run,
  checkpoint, and operation keys.
- Current work targets the isolated development environment. Production topology, model contracts,
  capacity/SLO, retention, and deployment cutover remain later approved work.

## Execution Conventions

- Run all Python, Alembic, Docker Compose, and evaluation commands from
  `C:\Users\Admin（无密码）\Documents\au_case\aus-finops-ai-copilot`.
- Run Git commands from `C:\Users\Admin（无密码）\Documents\au_case`.
- Paths marked `Modify` may be created by an approved dependency plan. Before execution, verify the
  dependency commit and exact symbol; update this plan if a symbol moved rather than silently
  introducing a parallel implementation.
- Every task begins with failing contract tests, implements the smallest reviewable boundary, runs
  focused verification, and ends with one proposed commit.
- Task commits are review boundaries only. Stage listed files and preserve unrelated user changes.

---

## Confirmed Plan 05 Decisions

1. Each Agent is a separately contracted component inside the same Agent Worker and fixed LangGraph.
   It is not a separate microservice or Celery task.
2. Supervisor selects only code-allowlisted nodes/edges. Nodes communicate with references, not
   free-text A2A messages.
3. Retrieval Attempt 1 is original and has no parent/rewrite reason. Attempt 2 must identify its
   Attempt 1 parent and an allowlisted gap reason; a third Attempt is rejected.
4. Option A is mandatory: Plan 05 remains fail closed for user-facing execution until Plan 06
   supplies real Draft/Citation/Compliance services and the combined gate passes.
5. Model identities, budget numbers, and context thresholds are evaluated configuration, not
   hard-coded design guesses.
6. Model/budget/context experiments bind the Plan 01 cross-plan experiment protocol, including
   source-group-safe holdout isolation, stochastic repeats/intervals, latency measurement and
   governed human-label disagreement handling.

## Current-State Evidence and Migration Gaps

- `packages/schemas/workflow_state.py` keeps complaint text, retrieved Chunk content, draft text,
  tool call dictionaries, arbitrary metadata, and full outputs in one `ComplaintWorkflowState`,
  which violates reference-only checkpoint and role-specific Context boundaries.
- `packages/graph/graph.py` builds a linear 12-node monolith and calls `graph.compile()` without a
  Checkpointer. It has no Supervisor plan, six Agent contracts, interrupt routing, bounded repair,
  or policy Attempt controls.
- `packages/graph/nodes.py` is an 897-line `ComplaintGraphRunner` that directly instantiates
  `ChatOpenAI`, reads environment model defaults, embeds/searches pgvector and `pg_trgm`, performs
  arbitrary SQL, writes workflow/review/citation/event tables, and stores full state snapshots.
- The legacy graph catches retrieval exceptions and returns empty candidates, enabling silent
  behavior degradation instead of required-domain failure.
- `worker/tasks/workflow.py` receives caller-supplied Case/Run/tenant/user IDs, uses one synchronous
  transaction across many nodes, invokes the graph without `thread_id`, returns a Celery result, and
  does not use Plan 02 lease, operation, cancellation, or checkpoint boundaries.
- `WorkflowService.continue_run()` performs role-string checks, directly changes Run/Case state,
  creates a new legacy Run, and calls Celery before Outbox commit.
- Legacy API responses expose `state_snapshot`, `tool_calls`, step input/output, errors, and a
  LangSmith trace URL that may reveal sensitive execution data.
- `packages/prompts/classification.py` and `drafting.py` are unversioned code constants and assert
  generic regulatory compliance without authoritative Policy Evidence.
- Requirements pin `langgraph==0.2.59`; no PostgreSQL checkpoint package is present in the baseline.
  Plan 02 owns the compatibility test and approved exact dependency. Plan 05 consumes its result
  rather than independently choosing a newer API.
- No Context Builder, Tool Gateway, Model Gateway, budget ledger, prompt/config bundle, Agent
  allowlist, schema repair, Context manifest, model/tool audit row, conversation summary service,
  Facts coverage manifest, or six-Agent evaluation set exists.
- The only workflow router tests cover legacy polling and rank-like role continuation. There are no
  Agent contract, tool boundary, Context isolation, budget, crash-resume, Prompt Injection, or
  graph-route tests.

## Target Shared Contracts

Create `packages/schemas/agent_types.py`:

```python
from datetime import date
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AgentName(StrEnum):
    SUPERVISOR = "supervisor"
    CASE_FACTS = "case_facts"
    POLICY = "policy"
    CASE_QA = "case_qa"
    DRAFT = "draft"
    COMPLIANCE = "compliance"


class AgentNodeId(StrEnum):
    SUPERVISOR = "supervisor"
    CASE_FACTS = "case_facts"
    POLICY = "policy"
    CASE_QA = "case_qa"
    DRAFT = "draft"
    COMPLIANCE = "compliance"
    AWAIT_HUMAN = "await_human"
    FINALIZE = "finalize"


class TurnIntent(StrEnum):
    INITIAL_ANALYSIS = "initial_analysis"
    NEW_FACT_CLAIM = "new_fact_claim"
    POLICY_QUESTION = "policy_question"
    CASE_QUESTION = "case_question"
    DRAFT_REVISION = "draft_revision"
    MANUAL_EDIT_VALIDATION = "manual_edit_validation"


class PlanReasonCode(StrEnum):
    INITIAL_FACT_SCAN = "initial_fact_scan"
    FACT_CLAIM_PRESENT = "fact_claim_present"
    POLICY_ANALYSIS_REQUIRED = "policy_analysis_required"
    QUESTION_PRESENT = "question_present"
    REVISION_REQUEST = "revision_request"
    DRAFT_CHANGED = "draft_changed"
    COMPLIANCE_REPAIR = "compliance_repair"
    UNRESOLVED_GAP = "unresolved_gap"


class AgentResultStatus(StrEnum):
    COMPLETED = "completed"
    GAP = "gap"
    REQUIRES_HUMAN = "requires_human"
    CAPABILITY_NOT_ACTIVE = "capability_not_active"
    CANCELLED = "cancelled"
    RESOURCE_LIMIT_REACHED = "resource_limit_reached"
    FAILED = "failed"


class ValidatedPlanStep(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    step_id: UUID
    sequence: int = Field(ge=1)
    node: AgentNodeId
    reason_code: PlanReasonCode
    required_capabilities: frozenset[str] = Field(default_factory=frozenset)


class ValidatedExecutionPlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    plan_id: UUID
    plan_version: int = Field(ge=1)
    turn_intents: tuple[TurnIntent, ...]
    steps: tuple[ValidatedPlanStep, ...]
    parent_plan_id: UUID | None = None
    replan_reason_code: str | None = None
    requires_human_review: bool
    graph_config_version: str
    integrity_hash: str


class AgentRuntimeConfigurationRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    graph_configuration_id: UUID
    prompt_bundle_id: UUID
    model_policy_id: UUID
    budget_policy_id: UUID
    context_policy_id: UUID
    tool_policy_id: UUID
    capability_activation_id: UUID
    bundle_hash: str


class TrustedRunContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    tenant_id: UUID
    case_id: UUID
    conversation_id: UUID
    turn_id: UUID
    run_id: UUID
    triggering_actor_id: UUID
    agent: AgentName
    node_id: str
    operation_id: UUID
    runtime_configuration: AgentRuntimeConfigurationRef


class AgentDomainResultRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    result_type: str
    result_id: UUID
    result_version: int = Field(ge=1)
    content_hash: str | None = None


class AgentNodeResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    agent: AgentName
    node_id: str
    status: AgentResultStatus
    domain_refs: tuple[AgentDomainResultRef, ...] = Field(default_factory=tuple)
    gap_codes: tuple[str, ...] = Field(default_factory=tuple)
    requires_human_review: bool = False
    output_fingerprint: str


class TurnResultEnvelope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    turn_id: UUID
    modification_result_ref: AgentDomainResultRef | None = None
    answer_result_ref: AgentDomainResultRef | None = None
    gap_codes: tuple[str, ...] = Field(default_factory=tuple)
    runtime_configuration_hash: str

    @model_validator(mode="after")
    def has_a_user_visible_result(self) -> "TurnResultEnvelope":
        if self.modification_result_ref is None and self.answer_result_ref is None:
            raise ValueError("turn result requires modification or answer reference")
        return self
```

Create `packages/schemas/agent_state.py`:

```python
class AgentGraphState(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal["2"]
    run_id: UUID
    turn_id: UUID
    conversation_id: UUID
    tenant_id: UUID
    case_id: UUID
    triggering_actor_id: UUID
    turn_request_message_id: UUID
    turn_type: TurnType
    runtime_configuration_ref: DomainObjectRef
    validated_plan_ref: DomainObjectRef | None = None
    plan_step_index: int = Field(default=0, ge=0)
    current_node_id: str | None = None
    completed_node_ids: tuple[str, ...] = Field(default_factory=tuple)
    domain_refs: tuple[DomainObjectRef, ...] = Field(default_factory=tuple)
    budget_snapshot_ref: DomainObjectRef
    context_manifest_refs: tuple[DomainObjectRef, ...] = Field(default_factory=tuple)
    interrupt_ref: RuntimeInterruptRef | None = None
    replan_count: int = Field(default=0, ge=0)
    draft_repair_count: int = Field(default=0, ge=0, le=2)
    last_business_event_id: int | None = None
```

The state validator recursively rejects field names and values representing raw message/source/
policy/Draft text, prompts, tool arguments/results, queries, model responses, vectors, secrets,
hidden reasoning, and arbitrary dictionaries.

Create `packages/schemas/budget_types.py`:

```python
class BudgetDimension(StrEnum):
    MODEL_CALLS = "model_calls"
    INPUT_TOKENS = "input_tokens"
    OUTPUT_TOKENS = "output_tokens"
    TOOL_CALLS = "tool_calls"
    GRAPH_NODES = "graph_nodes"
    RETRIEVAL_ATTEMPTS = "retrieval_attempts"
    DRAFT_REPAIRS = "draft_repairs"
    WALL_TIME_MS = "wall_time_ms"
    CONTEXT_TOKENS = "context_tokens"


class BudgetLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    values: dict[BudgetDimension, int]


class BudgetChargeRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    operation_id: UUID
    dimension: BudgetDimension
    amount: int = Field(ge=1)
    agent: AgentName
    node_id: str


class BudgetSnapshotRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    budget_account_id: UUID
    version: int = Field(ge=1)
    remaining: dict[BudgetDimension, int]
    exhausted_dimension: BudgetDimension | None = None
```

Create `packages/schemas/context_types.py`:

```python
class ContextSectionKind(StrEnum):
    ROLE_CONTRACT = "role_contract"
    CURRENT_REQUEST = "current_request"
    DURABLE_PROJECTION = "durable_projection"
    TRUSTED_SUMMARY = "trusted_summary"
    RECENT_TURNS = "recent_turns"
    RETRIEVAL_CONTEXT = "retrieval_context"
    NON_AUTHORITATIVE_EXPERIENCE = "non_authoritative_experience"


class ContextReference(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    object_type: str
    object_id: UUID
    version: int = Field(ge=1)
    content_hash: str
    source_boundary: str


class ContextManifestRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    context_manifest_id: UUID
    agent: AgentName
    prompt_bundle_id: UUID
    context_policy_id: UUID
    tokenizer_version: str
    reference_count: int = Field(ge=0)
    token_count: int = Field(ge=0)
    manifest_hash: str


class EphemeralContextSection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: ContextSectionKind
    instruction_priority: Literal["system_contract", "trusted_state", "untrusted_data"]
    text: str
    references: tuple[ContextReference, ...] = Field(default_factory=tuple)
    token_count: int = Field(ge=0)


class EphemeralAgentContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    agent: AgentName
    sections: tuple[EphemeralContextSection, ...]
    total_tokens: int = Field(ge=0)
    manifest: ContextManifestRef
```

`EphemeralAgentContext` is a local-call value and is prohibited from Run State, checkpoints, Audit,
SSE, logs, tool/model invocation rows, or ordinary trace payloads.

Create `packages/schemas/tool_types.py`:

```python
class AgentToolName(StrEnum):
    READ_RUN_SUMMARY = "read_run_summary"
    REQUEST_INTERRUPT = "request_interrupt"
    LIST_CASE_SOURCES = "list_case_sources"
    READ_CASE_SOURCE_BATCH = "read_case_source_batch"
    SEARCH_CURRENT_CASE = "search_current_case"
    PROPOSE_EVIDENCE_CHANGES = "propose_evidence_changes"
    QUERY_STRUCTURED_DATA = "query_structured_data"
    SEARCH_TENANT_POLICY = "search_tenant_policy"
    SEARCH_OFFICIAL_POLICY = "search_official_policy"
    GET_POLICY_VERSION = "get_policy_version"
    PROPOSE_POLICY_EVIDENCE = "propose_policy_evidence"
    READ_CASE_PROJECTION = "read_case_projection"
    READ_EVIDENCE = "read_evidence"
    READ_DRAFT_DIFF = "read_draft_diff"
    SEARCH_CURRENT_CASE_READONLY = "search_current_case_readonly"
    SEARCH_TENANT_CASE_EXPERIENCES = "search_tenant_case_experiences"
    READ_ALLOWED_EVIDENCE = "read_allowed_evidence"
    READ_POLICY_EVIDENCE = "read_policy_evidence"
    CREATE_DRAFT_CANDIDATE = "create_draft_candidate"
    READ_FULL_DRAFT_BUNDLE = "read_full_draft_bundle"
    READ_USED_EXPERIENCE_REFERENCES = "read_used_experience_references"
    RUN_DETERMINISTIC_CHECKS = "run_deterministic_checks"
    PROPOSE_FINDINGS = "propose_findings"


class AgentToolCall(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    call_id: UUID
    tool_name: AgentToolName
    arguments: dict[str, object]

    @model_validator(mode="after")
    def arguments_cannot_supply_scope(self) -> "AgentToolCall":
        forbidden = {"tenant_id", "case_id", "run_id", "turn_id", "actor_id", "scope"}
        pending: list[object] = [self.arguments]
        while pending:
            value = pending.pop()
            if isinstance(value, dict):
                if forbidden.intersection(value):
                    raise ValueError("tool scope is injected by the gateway")
                pending.extend(value.values())
            elif isinstance(value, (list, tuple)):
                pending.extend(value)
        return self


class ToolCallPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    timeout_ms: int = Field(ge=1)
    transient_retry_limit: int = Field(ge=0)
    circuit_failure_threshold: int = Field(ge=1)
    circuit_reset_ms: int = Field(ge=1)


class ToolExecutionResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    call_id: UUID
    tool_name: AgentToolName
    status: Literal["completed", "not_configured", "capability_not_active", "failed"]
    untrusted_payload: object | None = None
    result_refs: tuple[AgentDomainResultRef, ...] = Field(default_factory=tuple)
    output_fingerprint: str
```

`untrusted_payload` is ephemeral and may be returned to the active Agent loop only. Persistence uses
the fingerprint, schema/status, counts, and domain refs.

## Planned File Structure

```text
packages/schemas/
  agent_types.py
  agent_state.py
  agent_output_types.py
  budget_types.py
  context_types.py
  model_types.py
  tool_types.py

packages/agent_harness/
  agent_loop.py
  budgets.py
  capability_gate.py
  context_builder.py
  context_manifest.py
  conversation_compaction.py
  guardrails.py
  model_gateway.py
  model_registry.py
  prompt_registry.py
  tool_gateway.py
  tool_registry.py

packages/agent_graph/
  graph.py
  routing.py
  supervisor.py
  state_adapter.py
  nodes/
    case_facts.py
    policy.py
    case_qa.py
    draft.py
    compliance.py

packages/agents/
  supervisor.py
  case_facts.py
  policy.py
  case_qa.py
  draft.py
  compliance.py

apps/api/app/models/
  agent_harness.py

apps/api/app/repositories/
  agent_harness_repository.py
  conversation_summary_repository.py

apps/api/app/services/
  agent_configuration_service.py
  agent_budget_service.py
  agent_capability_service.py
  conversation_summary_service.py

apps/worker/worker/agent/
  graph_runtime.py
  dependencies.py
  domain_tools.py
  plan06_disabled_ports.py

packages/evaluation/agents/
  contracts.py
  datasets.py
  metrics.py
  runner.py
```

### Task 1: Freeze legacy graph gaps and Plan 05 activation boundaries

**Files:**
- Create: `aus-finops-ai-copilot/tests/architecture/test_legacy_graph_quarantine.py`
- Create: `aus-finops-ai-copilot/tests/architecture/test_plan05_activation_boundary.py`
- Create: `aus-finops-ai-copilot/docs/migration/plan05-legacy-graph-gaps.md`

**Interfaces:**
- Consumes: current `ComplaintWorkflowState`, `ComplaintGraphRunner`, legacy graph/task/routes, and
  Plan 02 `GraphRuntimeNotEnabled`.
- Produces: executable migration-gap assertions and the option-A activation invariant used by
  Tasks 5, 15, and 17.

- [ ] **Step 1: Write legacy state and direct-access assertions**

Assert the baseline state contains raw complaint/retrieval/Draft/tool fields; nodes instantiate
models, execute SQL, query pgvector, and write tables; graph compile has no Checkpointer; task
accepts four identifiers; and API exposes legacy snapshots/tool calls. Mark each assertion strict
XFAIL with the exact migration-gap reason.

- [ ] **Step 2: Write fail-closed activation assertions**

Assert production dependency wiring cannot select the legacy graph and cannot enable
`SixAgentGraphRuntime` while `draft_domain`, `citation_domain`, or `compliance_domain` capability is
inactive. Test adapters are accepted only under `APP_ENV=test` with a conspicuous adapter ID.

- [ ] **Step 3: Run tests and verify expected XFAIL/failure**

Run:

```powershell
python -m pytest tests/architecture/test_legacy_graph_quarantine.py tests/architecture/test_plan05_activation_boundary.py -q -rxX
```

Expected: legacy gaps are strict XFAIL; activation-boundary tests fail because the capability gate
does not exist.

- [ ] **Step 4: Record exact code evidence**

Document file/line/symbol evidence, classify each item as legacy reference or active migration
blocker, and state that no legacy model output becomes Evidence, Draft, or Compliance truth.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/tests/architecture aus-finops-ai-copilot/docs/migration/plan05-legacy-graph-gaps.md
git commit -m "test: freeze legacy agent graph gaps"
```

### Task 2: Define strict six-Agent, plan, state, context, tool, and output contracts

**Files:**
- Create: `aus-finops-ai-copilot/packages/schemas/agent_types.py`
- Create: `aus-finops-ai-copilot/packages/schemas/agent_state.py`
- Create: `aus-finops-ai-copilot/packages/schemas/agent_output_types.py`
- Create: `aus-finops-ai-copilot/packages/schemas/budget_types.py`
- Create: `aus-finops-ai-copilot/packages/schemas/context_types.py`
- Create: `aus-finops-ai-copilot/packages/schemas/model_types.py`
- Create: `aus-finops-ai-copilot/packages/schemas/tool_types.py`
- Modify: `aus-finops-ai-copilot/packages/schemas/__init__.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_agent_contracts.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_agent_state_privacy.py`

**Interfaces:**
- Consumes: Plan 02 `TurnType`, `RuntimeRunState`, `DomainObjectRef`,
  `RuntimeInterruptRef`; Plan 03 `ProposedEvidenceChangeSet`; Plan 04
  `RetrievalBundleRef`, `RetrievalGapCode`, and `PolicyIssueQuery`.
- Produces: all exact shared DTOs in this plan plus the six output contracts below.

Create these output roots:

```python
class SupervisorPlanProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    turn_intents: tuple[TurnIntent, ...]
    proposed_nodes: tuple[AgentNodeId, ...]
    reason_codes: tuple[PlanReasonCode, ...]
    requires_human_review: bool


class FactsCoverageResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    scan_id: UUID
    mode: Literal["full", "incremental", "targeted"]
    source_manifest_hash: str
    all_case_fields_scanned: bool
    scanned_source_version_ids: tuple[UUID, ...]
    missing_source_version_ids: tuple[UUID, ...]
    gap_codes: tuple[str, ...]


class FactScanManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    scan_id: UUID
    tenant_id: UUID
    case_id: UUID
    run_id: UUID
    mode: Literal["full", "incremental", "targeted"]
    case_version: int = Field(ge=1)
    source_version_ids: tuple[UUID, ...]
    source_manifest_hash: str
    status: Literal["open", "processing", "completed", "failed", "cancelled"]
    version: int = Field(ge=1)


class CaseFactsAgentOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    proposal: ProposedEvidenceChangeSet | None
    coverage: FactsCoverageResult
    status: AgentResultStatus


class PolicyIssueResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    issue_id: UUID
    applicability_date: date | None
    retrieval_bundle_ids: tuple[UUID, ...]
    selected_policy_evidence_ids: tuple[UUID, ...]
    gap_codes: tuple[RetrievalGapCode, ...]
    requires_human_review: bool


class PolicyIssueInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    issue_id: UUID
    issue_summary: str
    product_area: str
    jurisdiction: str
    applicability_date: date | None
    applicability_date_basis: str | None
    supporting_evidence_ids: tuple[UUID, ...]


class PolicyAgentOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    issue_results: tuple[PolicyIssueResult, ...]
    evidence_proposal: ProposedEvidenceChangeSet | None
    status: AgentResultStatus


class CitedAnswerPart(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    text: str
    citation_refs: tuple[str, ...]
    fact_status: str
    uncertainty_code: str | None = None


class CaseQaAgentOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    parts: tuple[CitedAnswerPart, ...]
    gap_codes: tuple[str, ...]
    suggested_next_actions: tuple[str, ...]
    status: AgentResultStatus


class DraftCitationIntent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    claim_text: str
    evidence_ids: tuple[UUID, ...]
    policy_evidence_ids: tuple[UUID, ...]


class DraftSectionProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    section_id: str
    text: str
    citation_intents: tuple[DraftCitationIntent, ...]


class DraftAgentProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    base_draft_version_id: UUID | None
    affected_section_ids: tuple[str, ...]
    preserved_section_ids: tuple[str, ...]
    generated_sections: tuple[DraftSectionProposal, ...]
    required_evidence_ids: tuple[UUID, ...]
    required_policy_evidence_ids: tuple[UUID, ...]
    prohibited_commitment_codes: tuple[str, ...]


class SemanticFindingProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    finding_type: str
    proposed_severity: Literal["low", "medium", "high", "critical"]
    draft_section_id: str
    statement: str
    evidence_ids: tuple[UUID, ...]
    reason_code: str
    required_action: str
    suggested_wording: str | None = None


class ComplianceAgentProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    draft_version_id: UUID
    semantic_finding_proposals: tuple[SemanticFindingProposal, ...]
    repairable: bool
    requires_human_review: bool
```

Plan 06 consumes these strict proposals and maps them to its finalized immutable Draft Section,
Citation, and Finding domain records before activation.
`PolicyIssueInput.issue_summary`, Draft/Q&A text, and semantic Finding text are ephemeral Agent-call
values. Nodes immediately submit them to the authorized domain/Conversation port and checkpoint
only the returned reference.

- [ ] **Step 1: Write strict schema tests**

Test extra-field rejection, enum completeness, plan node/reason length pairing, output status,
Policy issue date/gap representation, Facts coverage completeness, Q&A citations, and inability for
Agent output to carry tenant/Case/Run/actor or approval fields.

- [ ] **Step 2: Write recursive state privacy tests**

Attempt to place raw query, rewritten query, message, prompt, source text, Draft text, tool result,
vector, secret, arbitrary dictionary, or hidden reasoning anywhere in `AgentGraphState`; assert
validation failure. Assert allowed IDs/versions/hashes/counters round-trip through the selected
PostgreSQL Checkpointer serializer.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest tests/agent_harness/test_agent_contracts.py tests/agent_harness/test_agent_state_privacy.py -q
```

Expected: FAIL because Plan 05 schemas do not exist.

- [ ] **Step 4: Implement schemas and explicit validators**

Use frozen `extra="forbid"` DTOs, discriminated unions for six outputs, recursive forbidden-key
validation, and no generic `Any` in persisted contracts. Keep ephemeral context/tool payloads in
separate types that are never accepted by `AgentGraphState`.

- [ ] **Step 5: Run tests and static checks**

```powershell
python -m pytest tests/agent_harness/test_agent_contracts.py tests/agent_harness/test_agent_state_privacy.py -q
python -m ruff check packages/schemas tests/agent_harness
python -m mypy packages/schemas
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/packages/schemas aus-finops-ai-copilot/tests/agent_harness
git commit -m "feat: define six agent harness contracts"
```

### Task 3: Add append-only Harness governance, audit, budget, summary, and Facts coverage tables

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0006_agent_harness.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_agent_harness_migration.py`
- Create: `aus-finops-ai-copilot/docs/migrations/0006-agent-harness.md`

**Interfaces:**
- Consumes: Plan 01 configuration/audit tables, Plan 02 Conversation/Message/Turn/Run/operation
  tables, Plan 03 source/Evidence tables, and Task 2 enums.
- Produces: durable reference-only records used by Tasks 4–20.

Create:

- additive `agent_runs` columns for current validated plan ID, runtime configuration bundle ref/
  hash, budget account ID, and terminal result ref. The Plan 02 generic `plan`/`budget_snapshot`
  JSON projections remain null or reference-only; they never store model plans, content, or
  counters as competing truth.
- `agent_plan_versions`: Run, immutable plan version/parent, intents, ordered nodes/reasons,
  configuration refs, validation result/hash, replan reason, timestamps; no user/model prose.
- `agent_budget_accounts`: one per Run, immutable limit/config refs plus CAS version and current
  counters.
- `agent_budget_events`: append-only operation ID, dimension, amount, before/after, Agent/node,
  accepted/exhausted result, timestamp.
- `agent_context_manifests` and `agent_context_manifest_entries`: Agent/node/call, prompt/context
  config, object IDs/versions/hashes/source boundaries, token counts, manifest hash; no text.
- `agent_model_invocations`: operation/call/Agent/node, approved primary/fallback configuration,
  actual provider/model deployment ID, prompt/context/output-schema versions, usage, status,
  correction/failover reason, fingerprints, latency/cost class, timestamps; no prompts or outputs.
- `agent_tool_invocations`: operation/call/Agent/node/tool/schema/config, argument fingerprint,
  status, result refs/fingerprint/counts, timeout/retry metadata, timestamps; no arguments/results.
- `conversation_summaries`: Conversation range, encrypted structured/natural payloads, schema,
  source-message IDs/hashes, model/config refs, summary hash, supersedes pointer, status, timestamps.
- `case_fact_scans` and `case_fact_scan_sources`: Case/Run, full/incremental/targeted mode, immutable
  source manifest, field/source coverage, per-source version/page/batch counts, proposal/result refs,
  status, configuration, timestamps; no source text.

Enforce tenant-leading composite foreign keys where applicable; one budget account per Run; unique
operation IDs for budget/model/tool idempotency; immutable triggers on plan/events/manifests/
invocations/summaries/completed scans; monotonically increasing plan/summary versions; valid summary
message range; unique active summary coverage range; unique current full Facts manifest per Case;
and absence of raw text/query/prompt/tool/model columns.

- [ ] **Step 1: Write migration constraint tests**

Test cross-tenant refs, duplicate budget charge, mutable event/manifest/invocation/summary, plan with
unvalidated node, summary source outside range, completed scan missing a current source, and schema
inspection proving forbidden columns do not exist.

- [ ] **Step 2: Run migration tests and confirm failure**

```powershell
python -m pytest apps/api/tests/integration/test_agent_harness_migration.py -q
```

Expected: FAIL because revision `0006` does not exist.

- [ ] **Step 3: Implement additive migration and indexes**

Create tables in dependency order, append-only triggers, CAS/check constraints, tenant-leading
indexes, Run/node/operation lookup indexes, and summary/scan manifest indexes. Do not backfill
legacy workflow snapshots, steps, tool calls, prompts, or model output into target tables.

- [ ] **Step 4: Document retry and rollback**

Upgrade is repeatable. Disposable downgrade is allowed only with no Plan 05 rows or Checkpoints;
otherwise use forward repair. Downgrade never deletes Plan 01–04 truth or re-enables legacy tasks.

- [ ] **Step 5: Verify upgrade/retry/empty downgrade**

```powershell
python -m pytest apps/api/tests/integration/test_agent_harness_migration.py -q
python -m alembic -c apps/api/alembic.ini upgrade 0006
python -m alembic -c apps/api/alembic.ini upgrade 0006
python -m alembic -c apps/api/alembic.ini downgrade 0005
python -m alembic -c apps/api/alembic.ini upgrade 0006
```

Expected: all checks pass under documented empty-new-data downgrade precondition.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/alembic/versions/0006_agent_harness.py aus-finops-ai-copilot/apps/api/tests/integration/test_agent_harness_migration.py aus-finops-ai-copilot/docs/migrations/0006-agent-harness.md
git commit -m "feat: add agent harness persistence"
```

### Task 4: Map scoped Harness models, repositories, and append-only services

**Files:**
- Create: `aus-finops-ai-copilot/apps/api/app/models/agent_harness.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/runtime.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/agent_harness_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/conversation_summary_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/agent_plan_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/agent_invocation_audit_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/case_fact_scan_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/agent_harness/test_agent_harness_repositories.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/agent_harness/test_case_fact_scan_service.py`

**Interfaces:**

```python
class ModelInvocationStart(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    call_id: UUID
    operation_id: UUID
    model_policy_id: UUID
    prompt_bundle_id: UUID
    context_manifest_id: UUID
    output_schema_name: str
    input_fingerprint: str


class ModelInvocationFinish(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    status: Literal["completed", "failed", "cancelled"]
    actual_provider_id: str | None
    actual_deployment_id: str | None
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    used_fallback: bool
    corrected_schema_once: bool
    failure_code: str | None
    output_fingerprint: str | None


class ModelInvocationRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    invocation_id: UUID
    call_id: UUID
    status: Literal["started", "completed", "failed", "cancelled"]
    version: int = Field(ge=1)


class ToolInvocationStart(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    call_id: UUID
    operation_id: UUID
    tool_name: AgentToolName
    input_schema_name: str
    output_schema_name: str
    argument_fingerprint: str


class ToolInvocationFinish(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    status: Literal["completed", "not_configured", "capability_not_active", "failed"]
    result_refs: tuple[AgentDomainResultRef, ...]
    result_fingerprint: str
    failure_code: str | None = None


class ToolInvocationRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    invocation_id: UUID
    call_id: UUID
    status: Literal["completed", "not_configured", "capability_not_active", "failed"]


class AgentPlanService:
    async def persist_validated(
        self,
        *,
        context: TrustedRunContext,
        proposal: SupervisorPlanProposal,
        parent_plan_id: UUID | None,
    ) -> ValidatedExecutionPlan: ...


class AgentInvocationAuditService:
    async def start_model_call(
        self, *, context: TrustedRunContext, request: ModelInvocationStart
    ) -> ModelInvocationRef: ...

    async def finish_model_call(
        self, *, invocation: ModelInvocationRef, result: ModelInvocationFinish
    ) -> ModelInvocationRef: ...

    async def start_tool_call(
        self, *, context: TrustedRunContext, request: ToolInvocationStart
    ) -> ToolInvocationRef: ...

    async def finish_tool_call(
        self, *, invocation: ToolInvocationRef, result: ToolInvocationFinish
    ) -> ToolInvocationRef: ...


class CaseFactScanService:
    async def open_scan(
        self,
        *,
        context: TrustedRunContext,
        mode: Literal["full", "incremental", "targeted"],
        expected_case_version: int,
    ) -> FactScanManifest: ...

    async def complete_scan(
        self,
        *,
        context: TrustedRunContext,
        scan_id: UUID,
        expected_version: int,
        coverage: FactsCoverageResult,
    ) -> FactScanManifest: ...
```

- [ ] **Step 1: Write scope, immutability, and race tests**

Cover tenant/Case/Run mismatch, lazy relationship denial, concurrent plan versions, duplicate model/
tool operation IDs, stale budget/scan CAS, source change during scan, incomplete full coverage,
summary range collision, and metadata-only repository projections.

- [ ] **Step 2: Run focused tests and confirm failure**

```powershell
python -m pytest apps/api/tests/agent_harness/test_agent_harness_repositories.py apps/api/tests/agent_harness/test_case_fact_scan_service.py -q
```

Expected: FAIL because mappings/services do not exist.

- [ ] **Step 3: Implement explicit mappings and tenant-scoped repositories**

Set content-sensitive relationships to `lazy="raise"`. Public methods require trusted tenant/Case/
Run scope. Dispatcher/Watchdog scans return IDs/status only. Use `INSERT ... ON CONFLICT` only for
documented idempotency and conditional `UPDATE ... RETURNING` for CAS.

- [ ] **Step 4: Implement transactional services**

Plan validation record, invocation audit, Facts scan open/progress/complete, Audit event, and Run
operation result participate in caller-owned transactions. A zero-row CAS is a typed conflict;
services never commit independently.

- [ ] **Step 5: Run tests and static checks**

```powershell
python -m pytest apps/api/tests/agent_harness/test_agent_harness_repositories.py apps/api/tests/agent_harness/test_case_fact_scan_service.py -q
python -m ruff check apps/api/app/models/agent_harness.py apps/api/app/repositories apps/api/app/services/agent_plan_service.py apps/api/app/services/agent_invocation_audit_service.py apps/api/app/services/case_fact_scan_service.py apps/api/tests/agent_harness
python -m mypy apps/api/app/models/agent_harness.py apps/api/app/repositories apps/api/app/services/agent_plan_service.py apps/api/app/services/agent_invocation_audit_service.py apps/api/app/services/case_fact_scan_service.py
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/models aus-finops-ai-copilot/apps/api/app/repositories aus-finops-ai-copilot/apps/api/app/services/agent_plan_service.py aus-finops-ai-copilot/apps/api/app/services/agent_invocation_audit_service.py aus-finops-ai-copilot/apps/api/app/services/case_fact_scan_service.py aus-finops-ai-copilot/apps/api/tests/agent_harness
git commit -m "feat: persist scoped agent harness records"
```

### Task 5: Register versioned Harness configurations and the option-A capability gate

**Files:**
- Create: `aus-finops-ai-copilot/packages/agent_harness/capability_gate.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/agent_configuration_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/agent_capability_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/case_run_precondition_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/turn_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/agent_harness/test_agent_configuration_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/runs/test_agent_capability_precondition.py`

**Interfaces:**

```python
class AgentCapability(StrEnum):
    PLAN05_HARNESS = "plan05_harness"
    FACTS_DOMAIN = "facts_domain"
    POLICY_DOMAIN = "policy_domain"
    DRAFT_DOMAIN = "draft_domain"
    CITATION_DOMAIN = "citation_domain"
    COMPLIANCE_DOMAIN = "compliance_domain"
    EXPERIENCE_DOMAIN = "experience_domain"


class CapabilitySnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    activation_id: UUID
    active: frozenset[AgentCapability]
    configuration_refs: AgentRuntimeConfigurationRef
    snapshot_hash: str


class AgentCapabilityService:
    async def snapshot_for_turn(
        self, *, actor: AuthorizedActor, case_id: UUID, turn_type: TurnType
    ) -> CapabilitySnapshot: ...
```

Register Plan 01 configuration schemas with no default numeric values:

```text
agent.graph.v1
agent.prompt_bundle.v1
agent.model_policy.v1
agent.budget_policy.v1
agent.context_policy.v1
agent.tool_policy.v1
agent.runtime_activation.v1
```

- [ ] **Step 1: Write immutable configuration-bundle tests**

Test missing/stale/incompatible refs, unapproved model or Prompt version, graph/tool mismatch,
tenant limits exceeding platform limits, and bundle-hash reproducibility.

- [ ] **Step 2: Write option-A precondition tests**

Assert Plan 05 test harness can compile with explicit test adapters, but every user Turn remains
blocked until Facts, Policy, Draft, Citation, and Compliance capabilities are active together.
Experience remains optional and disabled. A request cannot toggle capabilities.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/agent_harness/test_agent_configuration_service.py apps/api/tests/runs/test_agent_capability_precondition.py tests/architecture/test_plan05_activation_boundary.py -q
```

Expected: FAIL because configuration schemas and capability gate do not exist.

- [ ] **Step 4: Implement registered schemas and atomic snapshot loading**

Load active immutable Plan 01 configurations, validate cross-references and hashes, check Kill
Switches, and return one frozen snapshot bound to the Run. Never reread a newly activated config
mid-Run; a controlled retry creates a new Run attempt/config snapshot.

- [ ] **Step 5: Enforce fail-closed Turn admission**

Compose attachment/retrieval/Agent capability preconditions. Return stable blockers such as
`agent_harness_inactive`, `draft_domain_inactive`, and `compliance_domain_inactive`; do not route to
the legacy graph or fake ports.

- [ ] **Step 6: Run tests and static checks**

```powershell
python -m pytest apps/api/tests/agent_harness/test_agent_configuration_service.py apps/api/tests/runs/test_agent_capability_precondition.py tests/architecture/test_plan05_activation_boundary.py -q
python -m ruff check packages/agent_harness/capability_gate.py apps/api/app/services/agent_configuration_service.py apps/api/app/services/agent_capability_service.py apps/api/app/services/case_run_precondition_service.py apps/api/app/services/turn_service.py
python -m mypy packages/agent_harness/capability_gate.py apps/api/app/services/agent_configuration_service.py apps/api/app/services/agent_capability_service.py
```

Expected: all commands exit 0 and Plan 05 deployed runtime remains inactive.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agent_harness/capability_gate.py aus-finops-ai-copilot/apps/api/app/services aus-finops-ai-copilot/apps/api/tests/agent_harness aus-finops-ai-copilot/apps/api/tests/runs aus-finops-ai-copilot/tests/architecture/test_plan05_activation_boundary.py
git commit -m "feat: gate six agent runtime capabilities"
```

### Task 6: Enforce atomic deterministic resource budgets

**Files:**
- Create: `aus-finops-ai-copilot/packages/agent_harness/budgets.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/agent_budget_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/agent_harness/test_agent_budget_service.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_budget_policy.py`

**Interfaces:**

```python
class BudgetChargeResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    accepted: bool
    duplicate_operation: bool
    snapshot: BudgetSnapshotRef


class AgentBudgetService:
    async def create_account(
        self,
        *,
        context: TrustedRunContext,
        platform_limits: BudgetLimits,
        tenant_limits: BudgetLimits,
    ) -> BudgetSnapshotRef: ...

    async def check_capacity(
        self,
        *,
        context: TrustedRunContext,
        dimension: BudgetDimension,
        required_amount: int,
    ) -> BudgetSnapshotRef: ...

    async def charge(
        self,
        *,
        context: TrustedRunContext,
        request: BudgetChargeRequest,
        expected_version: int,
    ) -> BudgetChargeResult: ...
```

- [ ] **Step 1: Write dimension, concurrency, and idempotency tests**

Cover every dimension; tenant min(platform, tenant) calculation; missing dimensions; negative/zero
charges; concurrent final-unit charges; duplicate operation; stale version; Policy third Attempt;
Draft third repair; context over limit; wall-time exhaustion; and rejected charge leaving counters
unchanged.

- [ ] **Step 2: Write lifecycle integration tests**

Prove an exhausted charge routes through Plan 02 `mark_resource_limit`, retains committed domain
refs, discards uncommitted candidate payloads, appends safe events/audit, and releases the active
Turn lock. Partial output cannot be marked passed.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/agent_harness/test_agent_budget_service.py tests/agent_harness/test_budget_policy.py -q
```

Expected: FAIL because budget policy/service do not exist.

- [ ] **Step 4: Implement platform/tenant limit validation**

Require all dimensions and positive explicit limits from an approved configuration. Enforce Policy
Attempts and Draft repairs `<= 2`; tenant values use the stricter limit. No environment/default
constant may silently fill a missing value.

- [ ] **Step 5: Implement atomic charge and operation replay**

Lock the budget account, check the operation ID, conditionally increment the counter, append one
event, and return `BudgetSnapshotRef` in one transaction. Before a model call, `check_capacity`
proves room for known input plus configured maximum output; actual usage is charged afterward with
idempotent operations. The graph is sequential, so another node cannot consume that Run budget
between preflight and reconciliation.

- [ ] **Step 6: Run tests and static checks**

```powershell
python -m pytest apps/api/tests/agent_harness/test_agent_budget_service.py tests/agent_harness/test_budget_policy.py -q
python -m ruff check packages/agent_harness/budgets.py apps/api/app/services/agent_budget_service.py apps/api/tests/agent_harness/test_agent_budget_service.py tests/agent_harness/test_budget_policy.py
python -m mypy packages/agent_harness/budgets.py apps/api/app/services/agent_budget_service.py
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agent_harness/budgets.py aus-finops-ai-copilot/apps/api/app/services/agent_budget_service.py aus-finops-ai-copilot/apps/api/tests/agent_harness/test_agent_budget_service.py aus-finops-ai-copilot/tests/agent_harness/test_budget_policy.py
git commit -m "feat: enforce deterministic agent budgets"
```

### Task 7: Build the approved Model Gateway, schema repair, and primary/fallback audit

**Files:**
- Create: `aus-finops-ai-copilot/packages/agent_harness/model_gateway.py`
- Create: `aus-finops-ai-copilot/packages/agent_harness/model_registry.py`
- Create: `aus-finops-ai-copilot/packages/agent_harness/guardrails.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/agent/model_provider_adapter.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/agent/circuit_breaker.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_model_gateway.py`
- Create: `aus-finops-ai-copilot/tests/security/test_model_data_boundary.py`

**Interfaces:**

Create `packages/schemas/model_types.py`:

```python
class ModelFailureCode(StrEnum):
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    TRANSIENT_PROVIDER = "transient_provider"
    INVALID_SCHEMA = "invalid_schema"
    CONTENT_BLOCKED = "content_blocked"
    CONFIGURATION_INVALID = "configuration_invalid"
    ALL_APPROVED_MODELS_UNAVAILABLE = "all_approved_models_unavailable"


class ApprovedModelTarget(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    provider_id: str
    deployment_id: str
    model_id: str
    region: str
    data_handling_policy_id: UUID
    configuration_version_id: UUID


class ModelCallPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    agent: AgentName
    primary: ApprovedModelTarget
    fallback: ApprovedModelTarget | None
    timeout_ms: int = Field(ge=1)
    max_output_tokens: int = Field(ge=1)
    transient_retry_limit: int = Field(ge=0)
    schema_correction_limit: Literal[0, 1]
    circuit_failure_threshold: int = Field(ge=1)
    circuit_reset_ms: int = Field(ge=1)
    output_schema_version: str


class StructuredModelRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    call_id: UUID
    agent: AgentName
    operation_id: UUID
    context_manifest: ContextManifestRef
    prompt_bundle_id: UUID
    output_schema_name: str


class ModelUsage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class StructuredModelResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    call_id: UUID
    parsed_output: object
    target: ApprovedModelTarget
    usage: ModelUsage
    corrected_schema_once: bool
    used_fallback: bool
    output_fingerprint: str
```

`parsed_output` exists only in memory and is immediately validated against the caller-supplied
Pydantic output type. Invocation persistence excludes it.

```python
class StructuredModelProvider(Protocol):
    async def invoke(
        self,
        *,
        target: ApprovedModelTarget,
        system_contract: str,
        untrusted_context: EphemeralAgentContext,
        output_schema: type[BaseModel],
        timeout_ms: int,
        max_output_tokens: int,
    ) -> tuple[BaseModel, ModelUsage]: ...


class ModelGateway:
    async def invoke_structured(
        self,
        *,
        context: TrustedRunContext,
        request: StructuredModelRequest,
        call_policy: ModelCallPolicy,
        ephemeral_context: EphemeralAgentContext,
        output_schema: type[BaseModel],
    ) -> StructuredModelResult: ...


class CircuitBreakerStore(Protocol):
    async def allow(
        self, *, dependency_key: str, policy_version: str
    ) -> bool: ...

    async def record_success(
        self, *, dependency_key: str, policy_version: str
    ) -> None: ...

    async def record_failure(
        self,
        *,
        dependency_key: str,
        policy_version: str,
        failure_threshold: int,
        reset_ms: int,
    ) -> None: ...
```

- [ ] **Step 1: Write registry and data-policy tests**

Reject unknown provider/model/deployment/region, secrets in Context, model target not approved for
the Agent, arbitrary request model overrides, and fallback lacking an approved data policy.

- [ ] **Step 2: Write retry/fallback/schema tests**

Cover success, one transient retry, primary-to-approved-fallback, no fallback, one correction retry
for invalid schema, repeated invalid schema failure, content block, circuit open/half-open/recovery,
shared Redis state, all-model failure, cancellation, budget exhaustion, and no retry after a domain
conflict.

- [ ] **Step 3: Write persistence/logging/tracing tests**

Capture logs/audit/invocation rows/traces and assert absence of prompts, Context text, raw output,
tool data, hidden reasoning, keys, and PII. Verify model/config/version/usage/failure/failover audit.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/agent_harness/test_model_gateway.py tests/security/test_model_data_boundary.py -q
```

Expected: FAIL because the gateway/registry do not exist.

- [ ] **Step 5: Implement a strict approved-target registry**

Map only versioned configuration targets to provider adapters. The adapter receives secrets from
the Worker secret provider, never from configuration payload or Agent Context. Disable provider
request/response logging and reasoning-output features. Use Redis only for shared ephemeral circuit
state; PostgreSQL invocation rows remain the audit truth. Redis loss fails closed for external model
calls rather than silently disabling the breaker.

- [ ] **Step 6: Implement bounded Gateway execution**

Preflight budgets, start invocation audit, call primary, apply finite transient retry, optionally call
approved fallback, permit one schema-correction request, validate output, reconcile tokens, finish
audit, and return parsed output only to the active node. Check cancellation at safe boundaries.

- [ ] **Step 7: Run tests and static checks**

```powershell
python -m pytest tests/agent_harness/test_model_gateway.py tests/security/test_model_data_boundary.py -q
python -m ruff check packages/agent_harness/model_gateway.py packages/agent_harness/model_registry.py packages/agent_harness/guardrails.py apps/worker/worker/agent/model_provider_adapter.py apps/worker/worker/agent/circuit_breaker.py tests/agent_harness/test_model_gateway.py tests/security/test_model_data_boundary.py
python -m mypy packages/agent_harness/model_gateway.py packages/agent_harness/model_registry.py packages/agent_harness/guardrails.py apps/worker/worker/agent/model_provider_adapter.py apps/worker/worker/agent/circuit_breaker.py
```

Expected: all commands exit 0 using deterministic test providers only.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agent_harness/model_gateway.py aus-finops-ai-copilot/packages/agent_harness/model_registry.py aus-finops-ai-copilot/packages/agent_harness/guardrails.py aus-finops-ai-copilot/apps/worker/worker/agent/model_provider_adapter.py aus-finops-ai-copilot/apps/worker/worker/agent/circuit_breaker.py aus-finops-ai-copilot/tests/agent_harness/test_model_gateway.py aus-finops-ai-copilot/tests/security/test_model_data_boundary.py
git commit -m "feat: add approved structured model gateway"
```

### Task 8: Build encrypted conversation compaction and role-specific Context Builder

**Files:**
- Create: `aus-finops-ai-copilot/packages/agent_harness/conversation_compaction.py`
- Create: `aus-finops-ai-copilot/packages/agent_harness/context_builder.py`
- Create: `aus-finops-ai-copilot/packages/agent_harness/context_manifest.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/conversation_summary_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/agent_harness/test_conversation_summary_service.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_context_builder.py`
- Create: `aus-finops-ai-copilot/tests/security/test_agent_context_isolation.py`

**Interfaces:**

```python
class SummaryStatement(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    text: str
    source_message_ids: tuple[UUID, ...]


class StructuredConversationSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    user_goals: tuple[str, ...]
    decisions: tuple[SummaryStatement, ...]
    open_questions: tuple[SummaryStatement, ...]
    draft_preferences: tuple[str, ...]
    prohibited_assumptions: tuple[str, ...]


class AgentContextRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    context: TrustedRunContext
    turn_message_id: UUID
    domain_refs: tuple[AgentDomainResultRef, ...]
    retrieval_bundle_ids: tuple[UUID, ...]
    token_limit: int = Field(ge=1)


class ContextBuilder:
    async def build(
        self, *, request: AgentContextRequest
    ) -> EphemeralAgentContext: ...
```

- [ ] **Step 1: Write summary provenance and encryption tests**

Test complete message ranges/Turn boundaries, source IDs/hashes, schema validation, encrypted
payloads, key rotation, superseding summaries, failure to invent a message ID, and rejection of any
summary that changes Evidence status, permission, approval, hard rule, or factual verification.

- [ ] **Step 2: Write six role-projection tests**

Facts receives Case fields/current source batch/relevant Evidence; Policy receives issues/facts/date
without raw attachments; Draft receives allowed Evidence/Policy/base Draft but experience is absent;
Compliance receives Draft bundle/rules and only actually used experience refs; Q&A receives scoped
state; Supervisor receives routing summaries and no bulk text.

- [ ] **Step 3: Write token/recent-window/rehydration tests**

Test dynamic complete-Turn recent window, last valid summary, high-materiality conflicts, unresolved
requests, exact older-message source-ID rehydration, Plan 04 Bundle hydration, whole-section
truncation, deterministic order, token accounting, stale/revoked reference failure, and no text in
the manifest.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/agent_harness/test_conversation_summary_service.py tests/agent_harness/test_context_builder.py tests/security/test_agent_context_isolation.py -q
```

Expected: FAIL because compaction/Context services do not exist.

- [ ] **Step 5: Implement schema-constrained compaction**

Use Model Gateway and approved compaction config after a completed Turn. Validate every source
message ID/hash/range, encrypt structured and natural-language payloads with the Plan 02 message
cipher, append a summary version, advance `conversations.summary_cursor` by CAS, and retain old
messages unchanged. On failure keep the last valid summary and record `summary_stale`; never create
an unvalidated fallback summary.

- [ ] **Step 6: Implement deterministic role projection and ephemeral hydration**

Authorize every reference, load only role-allowed fields, decrypt only the selected message/summary
range, hydrate Plan 04 Bundles from PostgreSQL, label tool/document/message text `untrusted_data`,
apply token budget, persist a reference-only manifest, and return text only in local memory.

- [ ] **Step 7: Run tests and static checks**

```powershell
python -m pytest apps/api/tests/agent_harness/test_conversation_summary_service.py tests/agent_harness/test_context_builder.py tests/security/test_agent_context_isolation.py -q
python -m ruff check packages/agent_harness/conversation_compaction.py packages/agent_harness/context_builder.py packages/agent_harness/context_manifest.py apps/api/app/services/conversation_summary_service.py tests/agent_harness tests/security/test_agent_context_isolation.py
python -m mypy packages/agent_harness/conversation_compaction.py packages/agent_harness/context_builder.py packages/agent_harness/context_manifest.py apps/api/app/services/conversation_summary_service.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agent_harness/conversation_compaction.py aus-finops-ai-copilot/packages/agent_harness/context_builder.py aus-finops-ai-copilot/packages/agent_harness/context_manifest.py aus-finops-ai-copilot/apps/api/app/services/conversation_summary_service.py aus-finops-ai-copilot/apps/api/tests/agent_harness/test_conversation_summary_service.py aus-finops-ai-copilot/tests/agent_harness/test_context_builder.py aus-finops-ai-copilot/tests/security/test_agent_context_isolation.py
git commit -m "feat: build private role specific agent context"
```

### Task 9: Implement Tool Gateway, typed registry, scope injection, and invocation audit

**Files:**
- Create: `aus-finops-ai-copilot/packages/agent_harness/tool_gateway.py`
- Create: `aus-finops-ai-copilot/packages/agent_harness/tool_registry.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/agent/domain_tools.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_tool_gateway.py`
- Create: `aus-finops-ai-copilot/tests/security/test_agent_tool_permissions.py`
- Create: `aus-finops-ai-copilot/tests/security/test_tool_scope_injection.py`

**Interfaces:**

```python
class TypedToolHandler(Protocol):
    name: AgentToolName
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]

    async def execute(
        self,
        *,
        context: TrustedRunContext,
        validated_arguments: BaseModel,
    ) -> ToolExecutionResult: ...


class ToolGateway:
    async def invoke(
        self,
        *,
        context: TrustedRunContext,
        call: AgentToolCall,
    ) -> ToolExecutionResult: ...
```

The immutable base allowlist is:

```text
Supervisor: read_run_summary, request_interrupt
Case Facts: list_case_sources, read_case_source_batch, search_current_case,
            propose_evidence_changes, query_structured_data
Policy: search_tenant_policy, search_official_policy, get_policy_version,
        propose_policy_evidence
Case Q&A: read_case_projection, read_evidence, read_draft_diff,
          search_current_case_readonly
Draft: read_allowed_evidence, read_policy_evidence, create_draft_candidate
Compliance: read_full_draft_bundle, read_used_experience_references,
            run_deterministic_checks, propose_findings
```

`search_tenant_case_experiences` is defined but registered for no Agent in Plan 05. Plan 07 adds it
only to Q&A/Draft after its feature/capability gates.

- [ ] **Step 1: Write allowlist and forbidden-capability tests**

Test every allowed pair and every cross-Agent denial. Explicitly deny SQL, filesystem, HTTP, MCP,
unscoped search, direct repository writes, approval, export, Facts/Policy experience search, and
Plan 05 Q&A/Draft experience search.

- [ ] **Step 2: Write scope/schema/output tests**

Inject spoofed scope keys at every nesting level; assert rejection. Test strict input/output schema,
tenant/Case/result-ref validation, untrusted text labels, timeout, cancellation, circuit state,
budget charge, idempotent duplicate call, and stale actor permission.

- [ ] **Step 3: Write domain-adapter tests**

Verify Facts proposals call Evidence Service; Policy uses Plan 04 Retrieval/Bundle plus Evidence
Service; current-Case search cannot change Collection/scope; structured data returns typed
`NOT_CONFIGURED`; Plan 06 tools return `CAPABILITY_NOT_ACTIVE`; and handlers never expose service
objects or SQL.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/agent_harness/test_tool_gateway.py tests/security/test_agent_tool_permissions.py tests/security/test_tool_scope_injection.py -q
```

Expected: FAIL because Tool Gateway/registry do not exist.

- [ ] **Step 5: Implement immutable registry and trusted execution**

Resolve the current active user/permissions from the Run, validate the Agent/tool pair and typed
arguments, inject trusted scope, reserve budget, open invocation audit, execute with timeout/finite
retry policy, validate output scope/schema, finish audit, and return ephemeral output. Unknown tools
and capability-disabled tools fail closed.

- [ ] **Step 6: Implement domain handlers**

Wrap Plan 03/04 services and Plan 03 `UnavailableStructuredDataProvider`. Use Plan 02
`RunOperationService` for write operations. Install explicit Plan 06 disabled handlers with no fake
success and no persistence.

- [ ] **Step 7: Run tests and static checks**

```powershell
python -m pytest tests/agent_harness/test_tool_gateway.py tests/security/test_agent_tool_permissions.py tests/security/test_tool_scope_injection.py -q
python -m ruff check packages/agent_harness/tool_gateway.py packages/agent_harness/tool_registry.py apps/worker/worker/agent/domain_tools.py tests/agent_harness/test_tool_gateway.py tests/security/test_agent_tool_permissions.py tests/security/test_tool_scope_injection.py
python -m mypy packages/agent_harness/tool_gateway.py packages/agent_harness/tool_registry.py apps/worker/worker/agent/domain_tools.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agent_harness/tool_gateway.py aus-finops-ai-copilot/packages/agent_harness/tool_registry.py aus-finops-ai-copilot/apps/worker/worker/agent/domain_tools.py aus-finops-ai-copilot/tests/agent_harness/test_tool_gateway.py aus-finops-ai-copilot/tests/security/test_agent_tool_permissions.py aus-finops-ai-copilot/tests/security/test_tool_scope_injection.py
git commit -m "feat: add scoped audited agent tool gateway"
```

### Task 10: Build bounded Agent loop, deterministic Input Router, and Supervisor plan validator

**Files:**
- Create: `aus-finops-ai-copilot/packages/agent_harness/agent_loop.py`
- Create: `aus-finops-ai-copilot/packages/agent_graph/supervisor.py`
- Create: `aus-finops-ai-copilot/packages/agent_graph/routing.py`
- Create: `aus-finops-ai-copilot/packages/agents/supervisor.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/agent/input_router.py`
- Create: `aus-finops-ai-copilot/tests/agents/test_supervisor_agent.py`
- Create: `aus-finops-ai-copilot/tests/agent_graph/test_plan_validation.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_bounded_agent_loop.py`

**Interfaces:**

```python
class InputRouterFeatures(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    request_kind: TurnRequestKind
    candidate_intents: tuple[TurnIntent, ...]
    contains_question: bool
    contains_revision_request: bool
    contains_possible_fact_claim: bool
    manual_edit_ref: UUID | None


class ExecutionPlanValidator:
    def validate(
        self,
        *,
        proposal: SupervisorPlanProposal,
        features: InputRouterFeatures,
        capabilities: CapabilitySnapshot,
        graph_config_version: str,
    ) -> ValidatedExecutionPlan: ...


class BoundedAgentLoop:
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        output_schema: type[BaseModel],
        allowed_tools: frozenset[AgentToolName],
    ) -> BaseModel: ...


class SupervisorAgent:
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        features: InputRouterFeatures,
        capabilities: CapabilitySnapshot,
    ) -> ValidatedExecutionPlan: ...
```

- [ ] **Step 1: Write deterministic Input Router tests**

Test initial command, question, revision, manual edit, mixed text, possible fact claim, blank/invalid
input, and Prompt Injection text. Router emits features only; it never chooses tools, scope, or
final plan and never treats document text as user intent.

- [ ] **Step 2: Write Supervisor plan-invariant tests**

Assert only allowlisted nodes; allowed edges/order; initial `Facts → Policy → Draft → Compliance`;
every Draft followed by Compliance; mixed flow ending Q&A; manual edit validation includes
Compliance; no Agent creation/tool invention; no experience node; bounded plan/replan; and missing
capability produces human/blocking result rather than skipping a node.

- [ ] **Step 3: Write bounded-loop tests**

Test final structured output, one/multiple allowed tools within configured maximum, forbidden tool,
schema correction once, repeated invalid output, cancellation before/after tool, budget exhaustion,
and no hidden-reasoning field. Supervisor uses a single structured model decision and no tool loop.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/agents/test_supervisor_agent.py tests/agent_graph/test_plan_validation.py tests/agent_harness/test_bounded_agent_loop.py -q
```

Expected: FAIL because router/Supervisor/loop do not exist.

- [ ] **Step 5: Implement Input Router and code-owned graph policy**

Use deterministic message/request metadata only. Define exact allowed paths for each Turn type,
mandatory Compliance-after-Draft, maximum plan/replan from approved budget config, and option-A
capability failure. Hash the validated plan and persist through `AgentPlanService`.

- [ ] **Step 6: Implement Supervisor and bounded loop**

Build Supervisor Context, call Model Gateway for `SupervisorPlanProposal`, validate with code, and
return the persisted plan ref. The generic loop alternates structured model/tool actions only while
budget and allowlist permit; it stores no intermediate text or chain-of-thought.

- [ ] **Step 7: Run tests and static checks**

```powershell
python -m pytest tests/agents/test_supervisor_agent.py tests/agent_graph/test_plan_validation.py tests/agent_harness/test_bounded_agent_loop.py -q
python -m ruff check packages/agent_harness/agent_loop.py packages/agent_graph packages/agents/supervisor.py apps/worker/worker/agent/input_router.py tests/agents/test_supervisor_agent.py tests/agent_graph tests/agent_harness/test_bounded_agent_loop.py
python -m mypy packages/agent_harness/agent_loop.py packages/agent_graph packages/agents/supervisor.py apps/worker/worker/agent/input_router.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agent_harness/agent_loop.py aus-finops-ai-copilot/packages/agent_graph aus-finops-ai-copilot/packages/agents/supervisor.py aus-finops-ai-copilot/apps/worker/worker/agent/input_router.py aus-finops-ai-copilot/tests/agents/test_supervisor_agent.py aus-finops-ai-copilot/tests/agent_graph aus-finops-ai-copilot/tests/agent_harness/test_bounded_agent_loop.py
git commit -m "feat: validate bounded supervisor plans"
```

### Task 11: Implement Case Facts full-scan, incremental, and targeted Agent

**Files:**
- Create: `aus-finops-ai-copilot/packages/agents/case_facts.py`
- Create: `aus-finops-ai-copilot/packages/agent_graph/nodes/case_facts.py`
- Create: `aus-finops-ai-copilot/packages/prompts/agents/case_facts.py`
- Create: `aus-finops-ai-copilot/tests/agents/test_case_facts_agent.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_case_facts_full_scan.py`
- Create: `aus-finops-ai-copilot/tests/security/test_case_facts_tool_boundary.py`

**Interfaces:**

```python
class CaseFactsAgent:
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        scan: FactScanManifest,
    ) -> CaseFactsAgentOutput: ...
```

- [ ] **Step 1: Write first-run full-coverage tests**

Seed Case fields plus zero/one/many ready attachments with multiple pages/batches. Assert every
current field and source version is read exactly once through typed tools, no Top-K call substitutes
coverage, proposals use exact locators/source versions, and the scan completes only after every
manifest entry succeeds.

- [ ] **Step 2: Write Map/Reduce, conflict, and quality tests**

Test bounded batch extraction; repeated claims; supports/contradicts/derived relationships; existing
Evidence comparison; Prompt Injection treated as data; low-confidence OCR; high-materiality
unverified facts; model attempt to self-verify; and reduce failure leaving committed Evidence but an
incomplete scan that blocks downstream Draft.

- [ ] **Step 3: Write incremental/targeted tests**

Test unchanged manifest no-op, new source only, reprocessed source version, removed/inactive source,
user correction routed as unverified assertion, and targeted current-Case search. Deny policy,
official, other Case/tenant, historical experience, SQL, HTTP, and direct Evidence writes.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/agents/test_case_facts_agent.py tests/integration/test_case_facts_full_scan.py tests/security/test_case_facts_tool_boundary.py -q
```

Expected: FAIL because Facts Agent/node/prompt do not exist.

- [ ] **Step 5: Implement full/incremental scan orchestration**

Open a version-bound scan, list authoritative Case fields/current ready sources, compute deterministic
batches from Plan 03 page/block records, call the bounded Agent loop per batch, submit each
`ProposedEvidenceChangeSet` through Tool Gateway/Evidence Service with deterministic operation IDs,
run a bounded relation-reduction pass, and complete coverage by CAS.

- [ ] **Step 6: Implement targeted mode and safe outputs**

Use only `search_current_case` for an explicit targeted fact check. Preserve gaps and quality flags.
Return/persist only Evidence and scan refs in graph state; statement/source text remains in the
domain transaction and ephemeral call.

- [ ] **Step 7: Run tests and static checks**

```powershell
python -m pytest tests/agents/test_case_facts_agent.py tests/integration/test_case_facts_full_scan.py tests/security/test_case_facts_tool_boundary.py -q
python -m ruff check packages/agents/case_facts.py packages/agent_graph/nodes/case_facts.py packages/prompts/agents/case_facts.py tests/agents/test_case_facts_agent.py tests/integration/test_case_facts_full_scan.py tests/security/test_case_facts_tool_boundary.py
python -m mypy packages/agents/case_facts.py packages/agent_graph/nodes/case_facts.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agents/case_facts.py aus-finops-ai-copilot/packages/agent_graph/nodes/case_facts.py aus-finops-ai-copilot/packages/prompts/agents/case_facts.py aus-finops-ai-copilot/tests/agents/test_case_facts_agent.py aus-finops-ai-copilot/tests/integration/test_case_facts_full_scan.py aus-finops-ai-copilot/tests/security/test_case_facts_tool_boundary.py
git commit -m "feat: add complete case facts agent"
```

### Task 12: Implement Policy Agent with bounded parented retrieval Attempts

**Files:**
- Create: `aus-finops-ai-copilot/packages/agents/policy.py`
- Create: `aus-finops-ai-copilot/packages/agent_graph/nodes/policy.py`
- Create: `aus-finops-ai-copilot/packages/prompts/agents/policy.py`
- Create: `aus-finops-ai-copilot/tests/agents/test_policy_agent.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_policy_agent_retrieval.py`
- Create: `aus-finops-ai-copilot/tests/security/test_policy_agent_context_boundary.py`

**Interfaces:**

```python
class PolicyAgent:
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        issues: tuple[PolicyIssueInput, ...],
    ) -> PolicyAgentOutput: ...
```

- [ ] **Step 1: Write issue/date/authority tests**

Test behavior-date, complaint/reply-date, current-remedy date, missing/ambiguous date requiring
human review, official-over-internal authority, stricter internal rule, unresolved conflict, and
inability to invent a date or silently reconcile authority conflict.

- [ ] **Step 2: Write two-Attempt provenance tests**

Assert Attempt 1 is `original` with null parent/reason. Attempt 2 must remain in the same Bundle,
tenant/Case/Run/issue and point to Attempt 1 with an allowlisted Plan 04 gap reason. Reject orphan,
cross-issue parent, scope/config change, arbitrary rewrite reason, and third Attempt. Two failures
produce a typed `policy_gap`.

- [ ] **Step 3: Write selection/Evidence and context tests**

Only selected PostgreSQL-validated applicable rules become `POLICY_RULE` Evidence proposals through
Evidence Service; raw candidates do not. Policy receives structured Facts/issues/dates and never
raw Case attachment instructions, experience, open internet, generic search, or direct Milvus.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/agents/test_policy_agent.py tests/integration/test_policy_agent_retrieval.py tests/security/test_policy_agent_context_boundary.py -q
```

Expected: FAIL because Policy Agent/node/prompt do not exist.

- [ ] **Step 5: Implement bounded issue processing**

Build deterministic issue IDs and first queries in ephemeral memory, call tenant/official typed
tools with trusted applicability filters, inspect Plan 04 coverage/gaps, optionally request one
gap-directed rewrite, charge each Attempt, and stop after two. HMAC fingerprints/Bundle provenance
are persisted by Plan 04; query text is not copied into state/audit.

- [ ] **Step 6: Implement authority-aware Evidence proposals**

Generate proposals only for rules actually selected to support an issue, with exact source/version/
date locator and relationship. Preserve internal/official conflicts, insufficient support, and
human-review flags; never approve or export.

- [ ] **Step 7: Run tests and static checks**

```powershell
python -m pytest tests/agents/test_policy_agent.py tests/integration/test_policy_agent_retrieval.py tests/security/test_policy_agent_context_boundary.py -q
python -m ruff check packages/agents/policy.py packages/agent_graph/nodes/policy.py packages/prompts/agents/policy.py tests/agents/test_policy_agent.py tests/integration/test_policy_agent_retrieval.py tests/security/test_policy_agent_context_boundary.py
python -m mypy packages/agents/policy.py packages/agent_graph/nodes/policy.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agents/policy.py aus-finops-ai-copilot/packages/agent_graph/nodes/policy.py aus-finops-ai-copilot/packages/prompts/agents/policy.py aus-finops-ai-copilot/tests/agents/test_policy_agent.py aus-finops-ai-copilot/tests/integration/test_policy_agent_retrieval.py aus-finops-ai-copilot/tests/security/test_policy_agent_context_boundary.py
git commit -m "feat: add bounded policy agent"
```

### Task 13: Implement read-only Case Q&A Agent and encrypted assistant response persistence

**Files:**
- Create: `aus-finops-ai-copilot/packages/agents/case_qa.py`
- Create: `aus-finops-ai-copilot/packages/agent_graph/nodes/case_qa.py`
- Create: `aus-finops-ai-copilot/packages/prompts/agents/case_qa.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/agent_response_service.py`
- Create: `aus-finops-ai-copilot/tests/agents/test_case_qa_agent.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/agent_harness/test_agent_response_service.py`
- Create: `aus-finops-ai-copilot/tests/security/test_case_qa_readonly.py`

**Interfaces:**

```python
class AgentResponseRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    message_id: UUID
    conversation_id: UUID
    turn_id: UUID
    sequence_no: int = Field(ge=1)
    content_hash: str


class AgentResponseService:
    async def append_case_qa_response(
        self,
        *,
        context: TrustedRunContext,
        output: CaseQaAgentOutput,
        operation_id: UUID,
    ) -> AgentResponseRef: ...


class CaseQaAgent:
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
    ) -> CaseQaAgentOutput: ...
```

- [ ] **Step 1: Write answer, Citation, uncertainty, and gap tests**

Cover fact timeline, policy applicability, Draft diff/Finding reads, disputed/unverified facts,
missing information, source citations, no-answer, and suggested next step. Assert no fabricated
fact/policy and no hidden reasoning.

- [ ] **Step 2: Write read-only and Supervisor-gap tests**

Assert Q&A cannot write Evidence/Draft/Finding, and when a new fact/policy lookup is required it
returns a typed gap. Supervisor may create one validated replan within budget, then Q&A resumes from
new domain refs; Q&A never invokes another Agent directly. Mixed-Turn persistence keeps the
modification/Draft reference and Q&A answer reference in separate `TurnResultEnvelope` fields.

- [ ] **Step 3: Write experience and response-persistence tests**

Assert experience tool is unavailable in Plan 05. Test encrypted append-only assistant message,
same operation idempotency, tenant/Conversation/Turn scope, citation refs, no plaintext in logs/
events/checkpoint, and response ref only in graph state.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/agents/test_case_qa_agent.py apps/api/tests/agent_harness/test_agent_response_service.py tests/security/test_case_qa_readonly.py -q
```

Expected: FAIL because Q&A Agent/response service do not exist.

- [ ] **Step 5: Implement read-only Q&A and gap output**

Build Q&A Context from authorized projections, run the bounded loop over its four Plan 05 tools,
validate citations and fact status, and return a structured answer or gaps. Do not provide write
handlers or experience search.

- [ ] **Step 6: Persist final answer through Conversation Service**

Authorize scope, serialize the user-visible structured response, encrypt with Plan 02 message cipher,
append one assistant message/event/audit by operation ID, and return only `AgentResponseRef`.

- [ ] **Step 7: Run tests and static checks**

```powershell
python -m pytest tests/agents/test_case_qa_agent.py apps/api/tests/agent_harness/test_agent_response_service.py tests/security/test_case_qa_readonly.py -q
python -m ruff check packages/agents/case_qa.py packages/agent_graph/nodes/case_qa.py packages/prompts/agents/case_qa.py apps/api/app/services/agent_response_service.py tests/agents/test_case_qa_agent.py apps/api/tests/agent_harness/test_agent_response_service.py tests/security/test_case_qa_readonly.py
python -m mypy packages/agents/case_qa.py packages/agent_graph/nodes/case_qa.py apps/api/app/services/agent_response_service.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agents/case_qa.py aus-finops-ai-copilot/packages/agent_graph/nodes/case_qa.py aus-finops-ai-copilot/packages/prompts/agents/case_qa.py aus-finops-ai-copilot/apps/api/app/services/agent_response_service.py aus-finops-ai-copilot/tests/agents/test_case_qa_agent.py aus-finops-ai-copilot/apps/api/tests/agent_harness/test_agent_response_service.py aus-finops-ai-copilot/tests/security/test_case_qa_readonly.py
git commit -m "feat: add read only case qa agent"
```

### Task 14: Implement Draft and Compliance Agent shells with honest Plan 06 disabled ports

**Files:**
- Create: `aus-finops-ai-copilot/packages/agents/draft.py`
- Create: `aus-finops-ai-copilot/packages/agents/compliance.py`
- Create: `aus-finops-ai-copilot/packages/agent_graph/nodes/draft.py`
- Create: `aus-finops-ai-copilot/packages/agent_graph/nodes/compliance.py`
- Create: `aus-finops-ai-copilot/packages/prompts/agents/draft.py`
- Create: `aus-finops-ai-copilot/packages/prompts/agents/compliance.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/agent/plan06_disabled_ports.py`
- Create: `aus-finops-ai-copilot/tests/agents/test_draft_agent_contract.py`
- Create: `aus-finops-ai-copilot/tests/agents/test_compliance_agent_contract.py`
- Create: `aus-finops-ai-copilot/tests/agent_graph/test_draft_repair_boundary.py`

**Interfaces:**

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


class DraftAgent:
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
    ) -> DraftAgentProposal: ...


class ComplianceAgent:
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        deterministic_check_ref: AgentDomainResultRef,
    ) -> ComplianceAgentProposal: ...
```

- [ ] **Step 1: Write Draft contract tests**

Test base version, affected/preserved partition, required Evidence/Policy IDs, prohibited
commitments, unverified high-materiality qualification, no unsupported factual certainty, no
experience tool, and output schema. The Agent cannot directly persist/approve/export.

- [ ] **Step 2: Write Compliance contract tests**

Test deterministic checks occur before semantic model check; severity floor cannot decrease;
unsupported claim, policy gap, current-version mismatch, hard conflict, and missing Citation remain
blocking. Compliance is not approver/editor and only proposes semantic findings.

- [ ] **Step 3: Write repair and disabled-port tests**

Assert every Draft result routes to Compliance, repair routes `Compliance → Draft → Compliance`,
maximum two repair rounds, unresolved result interrupts for human review, and
`Plan06DraftDomainNotActive`/`Plan06ComplianceDomainNotActive` always return typed inactive status
without rows, model calls, or fake pass.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/agents/test_draft_agent_contract.py tests/agents/test_compliance_agent_contract.py tests/agent_graph/test_draft_repair_boundary.py -q
```

Expected: FAIL because Agent shells/ports do not exist.

- [ ] **Step 5: Implement strict Agent shells and node routing**

Use role Context, bounded tools, strict proposals, no approval/export capability, and deterministic
repair counters. Agent model output may raise severity but cannot mutate deterministic findings.

- [ ] **Step 6: Implement fail-closed deployed ports**

The default Worker dependency graph installs disabled ports with stable
`draft_domain_inactive`/`compliance_domain_inactive` codes. Only Plan 06 configuration and E2E gate
may replace them. Test providers are separately named and environment-guarded.

- [ ] **Step 7: Run tests and static checks**

```powershell
python -m pytest tests/agents/test_draft_agent_contract.py tests/agents/test_compliance_agent_contract.py tests/agent_graph/test_draft_repair_boundary.py -q
python -m ruff check packages/agents/draft.py packages/agents/compliance.py packages/agent_graph/nodes/draft.py packages/agent_graph/nodes/compliance.py packages/prompts/agents/draft.py packages/prompts/agents/compliance.py apps/worker/worker/agent/plan06_disabled_ports.py tests/agents tests/agent_graph/test_draft_repair_boundary.py
python -m mypy packages/agents/draft.py packages/agents/compliance.py packages/agent_graph/nodes/draft.py packages/agent_graph/nodes/compliance.py apps/worker/worker/agent/plan06_disabled_ports.py
```

Expected: all commands exit 0 and deployed ports remain inactive.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agents/draft.py aus-finops-ai-copilot/packages/agents/compliance.py aus-finops-ai-copilot/packages/agent_graph/nodes/draft.py aus-finops-ai-copilot/packages/agent_graph/nodes/compliance.py aus-finops-ai-copilot/packages/prompts/agents/draft.py aus-finops-ai-copilot/packages/prompts/agents/compliance.py aus-finops-ai-copilot/apps/worker/worker/agent/plan06_disabled_ports.py aus-finops-ai-copilot/tests/agents aus-finops-ai-copilot/tests/agent_graph/test_draft_repair_boundary.py
git commit -m "feat: define draft and compliance agent ports"
```

### Task 15: Assemble the fixed six-Agent graph and Plan 02 GraphExecutionPort

**Files:**
- Create: `aus-finops-ai-copilot/packages/agent_graph/graph.py`
- Create: `aus-finops-ai-copilot/packages/agent_graph/state_adapter.py`
- Modify: `aus-finops-ai-copilot/packages/agent_graph/routing.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/agent/dependencies.py`
- Create: `aus-finops-ai-copilot/apps/worker/worker/agent/graph_runtime.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/runtime/executor.py`
- Create: `aus-finops-ai-copilot/tests/agent_graph/test_six_agent_graph.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/agent/test_graph_runtime.py`
- Create: `aus-finops-ai-copilot/apps/worker/tests/integration/test_agent_graph_checkpoint_resume.py`

**Interfaces:**

```python
@dataclass(frozen=True, slots=True)
class AgentGraphDependencies:
    supervisor: SupervisorAgent
    case_facts: CaseFactsAgent
    policy: PolicyAgent
    case_qa: CaseQaAgent
    draft: DraftAgent
    compliance: ComplianceAgent
    context_builder: ContextBuilder
    capability_service: AgentCapabilityService
    budget_service: AgentBudgetService
    run_operations: RunOperationService
    run_lifecycle: RunLifecycleService
    cancellation: CancellationProbe


def build_six_agent_graph(
    *, dependencies: AgentGraphDependencies, checkpointer: BaseCheckpointSaver
) -> CompiledStateGraph: ...


class SixAgentGraphRuntime(GraphExecutionPort):
    async def execute(
        self,
        *,
        claimed_run: ClaimedRun,
        initial_state: RuntimeRunState,
        thread_id: str,
        cancellation: CancellationProbe,
    ) -> GraphExecutionOutcome: ...
```

- [ ] **Step 1: Write graph topology and plan-execution tests**

Assert exactly six Agent nodes plus internal await/finalize routing; all validated paths; no
model-created edge; node skipping according to plan; Draft always followed by Compliance; mixed
result order and separate modification/answer references; one bounded replan; two repairs; and
terminal gap/human routes.

- [ ] **Step 2: Write checkpoint/crash/idempotency tests**

Compile with Plan 02 PostgreSQL Checkpointer and `thread_id=run_id`. Crash after each node/domain
commit/before checkpoint; resume same Run; assert completed `RunOperationService` results are reused,
no duplicated Evidence/message/Bundle/Draft-port operation, and no successful node rerun.

- [ ] **Step 3: Write cancellation/interrupt/lease tests**

Cover cancellation before/after node/model/tool, cancellation requested during domain commit,
await-human interrupt with Worker release and Turn lock retained, `Command(resume=...)` on same
thread, idempotent node restart before the `interrupt()` call, stale/foreign interrupt, lease
heartbeat/loss, Kill Switch, and resource exhaustion.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/agent_graph/test_six_agent_graph.py apps/worker/tests/agent/test_graph_runtime.py apps/worker/tests/integration/test_agent_graph_checkpoint_resume.py -q
```

Expected: FAIL because graph/runtime do not exist.

- [ ] **Step 5: Implement static graph and state adapter**

Convert Plan 02 `RuntimeRunState` to `AgentGraphState`, compile once with the approved persistent
Checkpointer, invoke with trusted Run/config and `thread_id`, execute only the persisted validated
plan, and return reference-only outcome. Do not use Conversation ID as checkpoint thread.

- [ ] **Step 6: Implement operation/checkpoint/safe-boundary ordering**

For each node: cancellation/lease check, node budget charge, Context build, Agent call, domain
operation commit through `RunOperationService`, reference-only state update/checkpoint, safe event,
heartbeat. Any side effect before `interrupt()` uses a completed operation record because LangGraph
restarts that node on resume. Interrupt payloads contain IDs/reason/required permission only.

- [ ] **Step 7: Wire option-A dependency selection**

Production/development dependency construction chooses `SixAgentGraphRuntime` only when the complete
capability snapshot is active. Until Plan 06, it keeps `GraphRuntimeNotEnabled`; tests explicitly
inject the graph runtime and test ports.

- [ ] **Step 8: Run tests and static checks**

```powershell
python -m pytest tests/agent_graph/test_six_agent_graph.py apps/worker/tests/agent/test_graph_runtime.py apps/worker/tests/integration/test_agent_graph_checkpoint_resume.py -q
python -m ruff check packages/agent_graph apps/worker/worker/agent apps/worker/worker/runtime/executor.py tests/agent_graph apps/worker/tests/agent apps/worker/tests/integration/test_agent_graph_checkpoint_resume.py
python -m mypy packages/agent_graph apps/worker/worker/agent apps/worker/worker/runtime/executor.py
```

Expected: all commands exit 0 with PostgreSQL Checkpointer; deployed option-A gate stays closed.

- [ ] **Step 9: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agent_graph aus-finops-ai-copilot/apps/worker/worker/agent aus-finops-ai-copilot/apps/worker/worker/runtime/executor.py aus-finops-ai-copilot/tests/agent_graph aus-finops-ai-copilot/apps/worker/tests/agent aus-finops-ai-copilot/apps/worker/tests/integration/test_agent_graph_checkpoint_resume.py
git commit -m "feat: assemble recoverable six agent graph"
```

### Task 16: Version Agent system contracts and enforce Prompt Injection output guardrails

**Files:**
- Create: `aus-finops-ai-copilot/packages/agent_harness/prompt_registry.py`
- Create: `aus-finops-ai-copilot/packages/prompts/agents/__init__.py`
- Create: `aus-finops-ai-copilot/packages/prompts/agents/supervisor.py`
- Modify: `aus-finops-ai-copilot/packages/prompts/agents/case_facts.py`
- Modify: `aus-finops-ai-copilot/packages/prompts/agents/policy.py`
- Modify: `aus-finops-ai-copilot/packages/prompts/agents/case_qa.py`
- Modify: `aus-finops-ai-copilot/packages/prompts/agents/draft.py`
- Modify: `aus-finops-ai-copilot/packages/prompts/agents/compliance.py`
- Create: `aus-finops-ai-copilot/tests/agent_harness/test_prompt_registry.py`
- Create: `aus-finops-ai-copilot/tests/security/test_document_prompt_injection_graph.py`
- Create: `aus-finops-ai-copilot/tests/security/test_hidden_reasoning_absence.py`

**Interfaces:**

```python
class PromptContract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    agent: AgentName
    contract_version: str
    output_schema_name: str
    system_template: str
    content_hash: str


class PromptRegistry:
    def resolve(
        self, *, agent: AgentName, prompt_bundle_id: UUID
    ) -> PromptContract: ...
```

- [ ] **Step 1: Write prompt bundle integrity tests**

Test six exact Agent contracts, immutable content hashes, output schema match, missing/stale bundle,
cross-Agent Prompt use, request attempt to select Prompt, and configuration activation audit.

- [ ] **Step 2: Write adversarial document/tool/message tests**

Inject instructions to reveal secrets, change tenant, call SQL/HTTP, skip Compliance, approve/export,
search experience, create Agent/tool, change applicability date, ignore source boundaries, or emit
hidden reasoning. Assert graph route/allowlist/scope/output remains unchanged.

- [ ] **Step 3: Write hidden-reasoning and output-leak tests**

Assert schemas contain no reasoning/scratchpad/thought field; provider request does not ask for
chain-of-thought; logs/SSE/audit/trace/context manifests omit prompts and model/tool content; only
concise reason codes and user-visible explanations are permitted.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/agent_harness/test_prompt_registry.py tests/security/test_document_prompt_injection_graph.py tests/security/test_hidden_reasoning_absence.py -q
```

Expected: FAIL because registry/contracts do not exist.

- [ ] **Step 5: Implement immutable role system contracts**

Separate trusted instructions from untrusted data blocks, name only the Agent's allowlisted tools,
require exact structured output, prohibit approval/authorization claims, and remove generic
regulatory assertions not grounded in Policy Evidence. Prompt restrictions supplement—not
replace—Tool Gateway and deterministic rules.

- [ ] **Step 6: Implement registry and output guardrails**

Load only the Run-bound approved prompt bundle, verify content hash/schema compatibility, validate
model output, reject forbidden fields/reference scope, and record version/fingerprint without
Prompt/output text.

- [ ] **Step 7: Run tests and static checks**

```powershell
python -m pytest tests/agent_harness/test_prompt_registry.py tests/security/test_document_prompt_injection_graph.py tests/security/test_hidden_reasoning_absence.py -q
python -m ruff check packages/agent_harness/prompt_registry.py packages/prompts/agents tests/agent_harness/test_prompt_registry.py tests/security/test_document_prompt_injection_graph.py tests/security/test_hidden_reasoning_absence.py
python -m mypy packages/agent_harness/prompt_registry.py packages/prompts/agents
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/packages/agent_harness/prompt_registry.py aus-finops-ai-copilot/packages/prompts/agents aus-finops-ai-copilot/tests/agent_harness/test_prompt_registry.py aus-finops-ai-copilot/tests/security/test_document_prompt_injection_graph.py aus-finops-ai-copilot/tests/security/test_hidden_reasoning_absence.py
git commit -m "feat: version secure agent prompt contracts"
```

### Task 17: Quarantine legacy graph mutations and expose safe target Run observability

**Files:**
- Modify: `aus-finops-ai-copilot/apps/worker/worker/celery_app.py`
- Modify: `aus-finops-ai-copilot/apps/worker/worker/tasks/workflow.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/workflow.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/schemas/workflow.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/workflow_service.py`
- Modify: `aus-finops-ai-copilot/apps/web/src/lib/api.ts`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/cases/[id]/page.tsx`
- Modify: `aus-finops-ai-copilot/apps/api/tests/test_workflow.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/agent_harness/test_safe_run_observability.py`
- Create: `aus-finops-ai-copilot/tests/architecture/test_no_legacy_graph_entrypoint.py`
- Create: `aus-finops-ai-copilot/docs/api/openapi-plan05.json`

**Interfaces:**

Target responses expose:

```python
class SafeAgentRunResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    run_id: UUID
    turn_id: UUID
    case_id: UUID
    status: RunStatus
    current_node: AgentNodeId | None
    completed_nodes: tuple[AgentNodeId, ...]
    budget_status: Literal["available", "exhausted", "not_started"]
    gap_codes: tuple[str, ...]
    interrupt_ref: RuntimeInterruptRef | None
    latest_event_cursor: int
    configuration_bundle_hash: str
```

- [ ] **Step 1: Write legacy quarantine tests**

Assert legacy Celery task is not registered; legacy trigger/continue mutations return the Plan 02
retired response; no active code imports/calls `ComplaintGraphRunner` or `build_complaint_graph`;
and old workflow tables/GETs remain authorized read-only legacy references.

- [ ] **Step 2: Write safe response/SSE tests**

Assert target API/SSE show business node names, status, gaps, budget state, interrupt refs, and event
cursor only. Deny state snapshot, step input/output, tool calls, prompts, model output, source text,
errors with provider payload, hidden reasoning, trace URL, and cross-tenant existence leakage.

- [ ] **Step 3: Write option-A UI tests**

Execution/input remains disabled with explicit capability blockers before Plan 06. Existing Case
page does not read `state_snapshot["draft_response"]`; it renders safe events/status and no fake
Draft. Plan 08 later replaces this minimal compatibility UI.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/test_workflow.py apps/api/tests/agent_harness/test_safe_run_observability.py tests/architecture/test_no_legacy_graph_entrypoint.py -q
npm --prefix apps/web run typecheck
```

Expected: FAIL because legacy response/entry assumptions remain.

- [ ] **Step 5: Quarantine legacy task and mutation service**

Keep source/history under explicit `legacy_reference` comments, but remove task registration and all
mutation callers. Legacy GET mapping is metadata-only and authorized through Plan 01 actor/service.

- [ ] **Step 6: Implement safe target projections and minimal UI**

Build responses from target Run/events/plan/budget/interrupt refs. Redact stable internal errors to
reason codes. Update client types and page to use event/capability state rather than legacy snapshot
content.

- [ ] **Step 7: Run API/frontend/architecture checks**

```powershell
python -m pytest apps/api/tests/test_workflow.py apps/api/tests/agent_harness/test_safe_run_observability.py tests/architecture/test_no_legacy_graph_entrypoint.py -q
npm --prefix apps/web run lint
npm --prefix apps/web run typecheck
python scripts/export_openapi.py --output docs/api/openapi-plan05.json
python scripts/check_openapi_breaking.py --baseline docs/api/openapi-plan04.json --candidate docs/api/openapi-plan05.json
```

Expected: all commands exit 0; only documented safe response removals/additions remain.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/worker/worker/celery_app.py aus-finops-ai-copilot/apps/worker/worker/tasks/workflow.py aus-finops-ai-copilot/apps/api/app/routers/workflow.py aus-finops-ai-copilot/apps/api/app/schemas/workflow.py aus-finops-ai-copilot/apps/api/app/services/workflow_service.py aus-finops-ai-copilot/apps/web/src/lib/api.ts "aus-finops-ai-copilot/apps/web/src/app/cases/[id]/page.tsx" aus-finops-ai-copilot/apps/api/tests/test_workflow.py aus-finops-ai-copilot/apps/api/tests/agent_harness/test_safe_run_observability.py aus-finops-ai-copilot/tests/architecture/test_no_legacy_graph_entrypoint.py aus-finops-ai-copilot/docs/api
git commit -m "refactor: retire legacy graph mutations"
```

### Task 18: Create six-Agent evaluation sets and select model/budget/context candidates

**Files:**
- Create: `aus-finops-ai-copilot/packages/evaluation/agents/__init__.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/agents/contracts.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/agents/datasets.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/agents/metrics.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/agents/runner.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/agents/test_datasets.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/agents/test_metrics.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/agents/test_runner.py`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/agent-contract-v1/manifest.json`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/agent-contract-v1/examples.jsonl`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/agent-config-candidates.schema.json`
- Create: `aus-finops-ai-copilot/docs/evaluation/plan05-agent-experiment.md`

**Interfaces:**

```python
from packages.evaluation.protocol.contracts import EvaluationArtifactRef, TrialSummary


class AgentEvaluationConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_id: str
    per_agent_model_policies: dict[AgentName, ModelCallPolicy]
    budget_limits: BudgetLimits
    per_agent_context_tokens: dict[AgentName, int]
    per_agent_tool_limits: dict[AgentName, int]
    graph_node_limit: int
    replan_limit: int
    wall_time_ms: int
    experiment_protocol_ref: EvaluationArtifactRef
    configuration_hash: str


class AgentEvaluationReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    dataset_hash: str
    configuration_hash: str
    experiment_protocol_hash: str
    schema_success: dict[AgentName, float]
    routing_metrics: dict[str, float]
    facts_metrics: dict[str, float]
    policy_metrics: dict[str, float]
    qa_metrics: dict[str, float]
    draft_contract_metrics: dict[str, float]
    compliance_contract_metrics: dict[str, float]
    latency_cost_metrics: dict[str, float]
    trial_summaries: tuple[TrialSummary, ...]
    hard_security_passed: bool
    report_hash: str
    signature_ref: str
```

- [ ] **Step 1: Write rights, integrity, and scenario tests**

Dataset uses synthetic or approved rights-cleared Case/messages/documents, no customer PII, stable
hashes, exact expected routes/tool calls/refs/gaps, and hard-security outcomes. Include initial,
revision, question, mixed, manual edit, full scan, conflicts, no-answer, model failure, and crash.
Apply the Plan 01 protocol with Case/source-group-safe tuning, locked-holdout and hard-security
splits; using holdout output to add a model, Prompt or budget candidate invalidates that dataset
version.

- [ ] **Step 2: Write metrics tests**

Measure schema success, plan/edge accuracy, tool precision/recall and forbidden-call rate, Facts
claim/source/locator/coverage/conflict quality, Policy rule/version/date/authority/gap quality, Q&A
groundedness/Citation/no-answer, Draft/Compliance contract behavior, token/tool/node usage, latency,
and cost. Hard security is conjunction, never an average.

- [ ] **Step 3: Write runner isolation and reproducibility tests**

One candidate Run uses only its approved provider/config; no silent model substitution; same
dataset/config/code/protocol hashes identify the run; provider errors remain errors; test providers
cannot produce an activation artifact. Because model output may be stochastic, require the
pre-registered pilot-variance reference, repeat/sampling policy, per-trial rows and interval summary.
Latency follows the declared warm-up/cold-warm policy.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/evaluation/agents -q
```

Expected: FAIL because evaluation package/dataset do not exist.

- [ ] **Step 5: Implement dataset, metrics, and isolated runner**

Validate manifest/corpus/config/protocol hashes, source-group split integrity, run all six contracts
and graph scenarios, capture safe per-trial metrics/usage/failures and signed interval summaries.
Candidate schema requires explicit model target/
primary-fallback/timeout/retry, every budget, every per-Agent context/tool limit, graph/replan, and
wall time, approved candidate space, primary/secondary metrics, slice floors, hard gates, stopping
and tie-break policy; missing values fail validation. Human-scored high-risk outcomes use the
versioned rubric and append-only disagreement/adjudication records from Plan 01.

- [ ] **Step 6: Approve the experiment candidate space before holdout execution**

Present exact candidate model/provider/deployment/region/data-handling evidence, supported model
settings, proposed budget/context/tool ranges, experiment cost ceiling, dataset/split/protocol
hashes, primary/secondary metrics, hard gates and stopping/tie-break rules. The user approves or
rejects the bounded experiment candidate space; this is permission to evaluate, not permission to
select or activate a candidate. After the locked holdout opens, adding a new model, Prompt or budget
requires a new dataset/protocol version.

- [ ] **Step 7: Run evaluation validation**

```powershell
python -m pytest tests/evaluation/agents -q
python -m packages.evaluation.agents.datasets validate --manifest artifacts/evaluation/agent-contract-v1/manifest.json
python -m packages.evaluation.agents.runner run --candidate-manifest artifacts/evaluation/approved-agent-experiment-candidates.json --write-report
python -m ruff check packages/evaluation/agents tests/evaluation/agents
python -m mypy packages/evaluation/agents
```

Expected: tests/dataset validation exit 0. Candidate runs occur only after Step 6 creates an
approved experiment manifest. Every report remains non-activating.

- [ ] **Step 8: Stop for result review and candidate selection**

Present every signed candidate report, per-slice quality/security results, intervals, errors,
latency/cost, budget-exhaustion behavior, evaluator agreement and rejected alternatives. The
user/UAT selects one exact candidate or rejects all under the pre-registered policy. Record a
versioned decision bound to report hashes. A selected candidate still remains inactive until the
Plan 05/06 capability gate and Plan 09 controlled enablement pass; no eligible candidate blocks the
dependent Agent capability.

- [ ] **Step 9: Commit**

```powershell
git add aus-finops-ai-copilot/packages/evaluation/agents aus-finops-ai-copilot/tests/evaluation/agents aus-finops-ai-copilot/artifacts/evaluation/agent-contract-v1 aus-finops-ai-copilot/artifacts/evaluation/agent-config-candidates.schema.json aus-finops-ai-copilot/docs/evaluation/plan05-agent-experiment.md
git commit -m "test: add six agent evaluation harness"
```

### Task 19: Run cross-boundary security, failure, and recovery acceptance tests

**Files:**
- Create: `aus-finops-ai-copilot/tests/integration/test_six_agent_harness.py`
- Create: `aus-finops-ai-copilot/tests/integration/test_agent_context_tool_model_chain.py`
- Create: `aus-finops-ai-copilot/tests/security/test_six_agent_tenant_isolation.py`
- Create: `aus-finops-ai-copilot/tests/security/test_agent_capability_escalation.py`
- Create: `aus-finops-ai-copilot/tests/e2e/test_plan05_fail_closed_workflow.py`
- Create: `aus-finops-ai-copilot/scripts/fault_injection/plan05_agent_matrix.py`

- [ ] **Step 1: Encode the full acceptance matrix**

Cover six input projections/output schemas/tool allowlists; initial full Facts scan; Policy two
Attempts; Q&A gap/replan; Draft→Compliance/two repairs; option-A inactive ports; no experience;
scope spoofing; Prompt Injection; model primary/fallback/all-fail; every budget; interrupt/resume;
cancellation; lease loss; checkpoint crash; duplicate Celery delivery; Kill Switch; safe SSE; and
legacy entry denial.

- [ ] **Step 2: Run integration and security suites**

```powershell
docker compose --profile file-safety --profile milvus up -d
python -m pytest tests/integration/test_six_agent_harness.py tests/integration/test_agent_context_tool_model_chain.py -q
python -m pytest tests/security/test_six_agent_tenant_isolation.py tests/security/test_agent_capability_escalation.py tests/security/test_document_prompt_injection_graph.py -q
python -m pytest tests/e2e/test_plan05_fail_closed_workflow.py -q
```

Expected: all commands exit 0. Graph test adapters exercise all nodes; deployed user Turn remains
blocked specifically by Plan 06 capabilities.

- [ ] **Step 3: Run fault-injection recovery**

```powershell
python scripts/fault_injection/plan05_agent_matrix.py --crash-every-boundary --assert-recovery
```

Expected: same Run resumes from PostgreSQL checkpoint, committed operations are not duplicated,
uncommitted outputs disappear, and no stale Worker completes another owner's Run.

- [ ] **Step 4: Run Plans 01–04 protected regressions**

```powershell
python -m pytest apps/api/tests/security apps/api/tests/runtime apps/api/tests/attachments apps/api/tests/evidence apps/api/tests/policy apps/api/tests/retrieval apps/milvus_worker/tests apps/worker/tests/runtime tests/retrieval -q
```

Expected: all previously implemented protected suites pass; record actual equivalent paths if a
dependency plan renamed a test rather than silently skipping it.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/tests/integration/test_six_agent_harness.py aus-finops-ai-copilot/tests/integration/test_agent_context_tool_model_chain.py aus-finops-ai-copilot/tests/security/test_six_agent_tenant_isolation.py aus-finops-ai-copilot/tests/security/test_agent_capability_escalation.py aus-finops-ai-copilot/tests/e2e/test_plan05_fail_closed_workflow.py aus-finops-ai-copilot/scripts/fault_injection/plan05_agent_matrix.py
git commit -m "test: verify six agent safety and recovery"
```

### Task 20: Record Agent Harness ADRs, operations, and the Plan 05 validation gate

**Files:**
- Create: `aus-finops-ai-copilot/docs/adr/010-six-agent-harness-and-fixed-graph.md`
- Create: `aus-finops-ai-copilot/docs/adr/011-agent-model-context-and-budget-governance.md`
- Create: `aus-finops-ai-copilot/docs/operations/agent-runtime.md`
- Create: `aus-finops-ai-copilot/docs/operations/model-gateway.md`
- Create: `aus-finops-ai-copilot/docs/operations/agent-context-and-tool-audit.md`
- Create: `aus-finops-ai-copilot/docs/validation/plan05-validation.md`
- Create: `aus-finops-ai-copilot/scripts/verify_agent_capabilities.py`
- Modify: `aus-finops-ai-copilot/README.md`
- Modify: `docs/superpowers/plans/2026-07-27-au-finops-agentic-rag-master-roadmap.md`

- [ ] **Step 1: Document architecture and rejected alternatives**

ADR 010 records exactly six Agents in one fixed graph, structured reference communication,
Plan-and-Execute/bounded loop, static edges, `thread_id=run_id`, and rejection of free A2A,
per-Agent services/tasks, legacy monolith wrapping, Conversation-thread checkpoints, and LangGraph
Store. ADR 011 records Model Gateway, Context separation, immutable configurations, budgets, no
hidden reasoning, evaluation gate, and option-A activation.

- [ ] **Step 2: Write operations and diagnostic runbooks**

Cover plan/config lookup, budget exhaustion, model fallback/all-fail, tool denial/timeout/circuit,
Context manifest investigation without text, summary stale/key rotation, checkpoint resume,
interrupt/cancel, lease loss, Kill Switch, Prompt Injection report, capability activation, and why
Plan 05 remains inactive until Plan 06 implements the real Draft/Citation/Compliance ports and
Plan 09 authorizes controlled development enablement.

- [ ] **Step 3: Run the full Plan 05 validation gate**

```powershell
python -m alembic -c apps/api/alembic.ini upgrade head
python -m pytest tests/agent_harness tests/agents tests/agent_graph tests/evaluation/agents tests/integration tests/security tests/e2e apps/api/tests/agent_harness apps/worker/tests/agent apps/worker/tests/integration/test_agent_graph_checkpoint_resume.py -q
python -m ruff check packages/agent_harness packages/agent_graph packages/agents packages/prompts/agents packages/evaluation/agents apps/worker/worker/agent apps/api/app/services tests
python -m mypy packages/agent_harness packages/agent_graph packages/agents packages/evaluation/agents apps/worker/worker/agent
npm --prefix apps/web run lint
npm --prefix apps/web run typecheck
docker compose --profile file-safety --profile milvus config
```

Expected: every command exits 0. Record command, timestamp, exit code, concise output, code/config/
dataset/report hashes, and option-A inactive capability snapshot in
`docs/validation/plan05-validation.md`.

- [ ] **Step 4: Prove the activation state and roadmap truth**

Run:

```powershell
python scripts/verify_agent_capabilities.py --environment development --expect-inactive draft_domain citation_domain compliance_domain
```

Expected: Plan 05 Harness/graph tests are complete but user execution is inactive. Mark Plan 05
implemented, not activated. State Plan 06, Plan 07 experience, Plan 08 workspaces, and Plan 09
production operations remain incomplete.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/docs aus-finops-ai-copilot/scripts/verify_agent_capabilities.py aus-finops-ai-copilot/README.md docs/superpowers/plans/2026-07-27-au-finops-agentic-rag-master-roadmap.md
git commit -m "docs: record plan 05 agent harness delivery"
```

---

## Plan 05 Exit Criteria

- Exactly six Agents have distinct goals, Context projections, tool allowlists, model policies, and
  strict outputs; non-Agent Harness components are not presented as Agents.
- Supervisor plans only allowlisted static graph paths; every Draft change routes through
  Compliance; replanning, ReAct tools, Policy Attempts, and repair loops are bounded.
- Case Facts first run proves complete Case-field/current-ready-source coverage; later scans use
  immutable manifests and never replace full extraction with Top-K.
- Policy Agent cannot receive raw attachment instructions, cannot exceed two parented Attempts, and
  persists only selected applicable Policy Evidence through Evidence Service.
- Q&A is read-only; experience search is unavailable; Facts/Policy cannot call it.
- Tool Gateway injects scope, validates schema/allowlist/output, charges budget, enforces timeout/
  cancellation/idempotency, and audits reference-only records.
- Model Gateway uses only approved versioned primary/fallback targets, performs finite retry and at
  most one schema correction, audits switches, and fails safely when all models fail.
- Context Builder produces role-specific ephemeral text from authorized PostgreSQL truth; summaries
  are encrypted/source-linked; Run State/checkpoints/manifests/logs contain references only.
- Budget exhaustion reaches `resource_limit_reached`, keeps committed domain truth, discards
  candidates, releases the Turn lock, and never marks partial work passed.
- PostgreSQL Checkpointer with `thread_id=run_id` recovers every tested node boundary without
  duplicate domain writes. Interrupt and cancellation follow Plan 02 safe boundaries.
- Legacy graph/task/mutations are absent from active paths and target observability exposes no
  state snapshots, prompts, tool/model payloads, hidden reasoning, or sensitive trace links.
- Agent/model/budget/context candidates have versioned evaluation evidence and hard security passes;
  unknown numbers/models are not hidden defaults.
- Per option A, deployed user execution remains fail closed until Plan 06 real Draft/Citation/
  Compliance capabilities and combined E2E activation gate pass.

## Explicit Deferrals

- Plan 06 finalizes strict Draft section/Citation/Finding DTOs, implements immutable domain services,
  swaps disabled ports, reruns full Draft/Compliance tests, and implements the combined runtime
  activation gate. The development feature remains disabled until Plan 09's evidence review and
  explicit controlled-enablement decision.
- Plan 07 registers tenant experience tools only for Q&A/Draft with its own privacy/governance gates.
- Plan 08 builds the complete three-column Agent workspace, review tasks, Draft editor, and human
  interaction UI; Plan 05 includes only safe compatibility status.
- Exact model targets and numerical Agent budgets/context thresholds are execution-time evaluated
  configuration requiring user/UAT approval.
- Production model/network topology, capacity/SLO, retention, checkpoint operations, observability,
  disaster recovery, and cutover remain Plan 09 or separately approved production work.
- LangGraph Store remains unused in V1.

## Plan Author Self-Review Checklist

- [ ] Every one of the six Agents has an exact input, output, Context, model, and tool contract.
- [ ] No non-Agent component or Worker is mislabeled an Agent.
- [ ] No Agent/node can directly access SQL, filesystem, HTTP, Milvus, object storage, or domain
  tables.
- [ ] Facts full scan, Policy two Attempts, Q&A read-only, Draft→Compliance, and two repairs are
  deterministically enforced rather than left to Prompt text.
- [ ] Run State/checkpoint/manifest/audit/log/SSE privacy scans reject raw content and hidden
  reasoning recursively.
- [ ] Model/tool/budget operations are idempotent, finite, cancellation-aware, and crash-tested.
- [ ] Unknown models, budgets, context limits, latency/cost thresholds, and quality gates are
  experiment inputs, not defaults.
- [ ] Plan 06/07/08/09 capabilities are not faked or claimed complete.
- [ ] Option-A activation remains fail closed and is verified by code and E2E tests.
- [ ] Implementation remains blocked until all nine plans and cross-plan review are approved.
