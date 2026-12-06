# ADR 012: Immutable Draft, Compliance, Approval, and Export Boundaries

**Status:** Accepted

## Context

Case responses may contain high-impact financial and regulatory statements. A mutable Draft,
an approval detached from exact content, or a renderer that bypasses business checks would make
the decision trail unreliable.

## Decision

- Every Draft is a new immutable version. Human edits and Agent repairs create new versions; they
  never overwrite an approved or previously validated version.
- Every changed Draft receives a complete Citation reconstruction and Compliance evaluation.
  Deterministic safety rules remain authoritative, and Critical or hard-blocking results cannot be
  waived.
- Final approval is a business-specific four-eyes action. A different human Compliance Reviewer
  approves or rejects a Case Handler submission for one exact Draft version and content hash.
  Agents, Workers, service accounts, and System Administrators cannot approve.
- Copy, download, and DOCX/PDF export are controlled application responses. They require both
  authorization and the later domain eligibility proof for the exact approved Draft; a permission
  alone is insufficient. This is an application-level gate, not DRM: once an authorized user has
  received plaintext, the product cannot control operating-system capture or onward handling.
- Rendering is asynchronous and produces immutable, auditable artifacts. Delivery to a complainant
  is disabled in the first release; any DeliveryProvider is a disabled adapter until separately
  approved.
- Greenfield imports no legacy Draft, Citation, Review, router, or graph write path. Any future
  legacy-data import is a separately approved migration project and remains quarantined until then.
- Draft review-task states are `open`, `assigned`, `in_review`, `resolved`, `cancelled`, and
  `superseded`. Only the first three are open. PostgreSQL enforces at most one open task for each
  tenant, domain target, and task type; replacement tasks are permitted only after the prior task
  reaches a terminal state.
- The combined Plan 05/06 runtime is evidence-bound. Its immutable activation record must bind the
  exact Agent configuration bundle, Draft template, Citation and Compliance rulesets, semantic
  evaluator, Gold Set, experiment protocol, renderer and PostgreSQL checkpointer dependencies.
  It also requires separately recorded migration, end-to-end, security, UAT and controlled-
  enablement evidence. A configuration flag, environment variable, Agent, Worker, or service
  account cannot substitute for any of those records.

## Consequences

Plan 06 services must use append/version/supersede records, CAS projections where state is
mutable, trusted scope, and transactional boundaries. Plaintext Draft content is never valid Run
State, checkpoint, Outbox, Celery payload, ordinary audit data, SSE payload, or log content.
When a required hash or evidence reference changes, the activation snapshot is rejected and the
Worker cannot install Draft or Compliance mutation ports. Kill Switch checks remain in force after
the evidence check. Development remains capability-off until the complete Plan 06 gate passes.
