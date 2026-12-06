# Platform Security Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to execute this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking. Do not begin execution until the user has approved this plan and all nine plans in the master roadmap.

**Goal:** Replace the legacy single-role, rank-based authorization and unsafe development bypass with a tenant-scoped, multi-role security foundation; add immutable audit, versioned configuration, four-eyes administration, Kill Switch controls, repeatable database migrations, and the approved Milvus development prerequisites.

**Architecture:** JWT establishes identity and requested tenant only. The API resolves the current active user, tenant membership, role assignments, independent permissions, and resource scope from PostgreSQL into an immutable `AuthorizedActor`. Domain services—not prompts or route naming—enforce authorization. PostgreSQL remains the business truth for identity, grants, approvals, configuration, Kill Switch state, and audit. Milvus Standalone is added as development infrastructure with separate internal object storage and least-privilege service accounts, but retrieval/indexing behavior is implemented in later plans.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 async, Alembic, PostgreSQL 16, pytest/pytest-asyncio, Docker Compose, Milvus Standalone, etcd, MinIO, PyMilvus compatibility tooling.

## Global Constraints

- Run Python, Alembic, Docker, npm, and test commands from `aus-finops-ai-copilot/` unless a task
  explicitly says otherwise. Run Git commands whose pathspec starts with `aus-finops-ai-copilot/`
  from the workspace root; switch directories explicitly instead of relying on an implicit cwd.
- The confirmed design specification at
  `docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`
  is the product and security Source of Truth.
- This plan upgrades the development environment only. It does not describe or perform an
  in-place production migration, production traffic cutover, or production rollback topology.
- Do not implement later-plan domain models early. This plan may define permission constants for
  later capabilities, but it must not create fake policy, evidence, draft, or historical-experience
  workflows.
- Human roles are non-linear and multi-valued:
  `case_handler`, `compliance_reviewer`, `knowledge_manager`,
  `system_administrator`, and `audit_risk_reader`.
- `system_administrator` has no default Case body, attachment, Evidence, Draft, or Case audit
  access.
- Authentication claims are not the authorization truth. A token-provided role is ignored.
- All tenant, actor, membership, and resource scope is server-resolved and passed as typed data.
- Agents, Workers, service accounts, and system actors cannot satisfy human approval steps.
- The same human cannot complete both steps of a four-eyes decision even when they have multiple
  roles.
- Emergency stop actions may be performed by one authorized human; restoring access or service
  requires the required independent approval.
- Migrations are forward-oriented, repeatable, auditable, and preserve old audit records. A
  downgrade may remove newly created empty structures in development, but must refuse to erase
  newly generated audit or approval history.
- No Milvus image may use `latest`. The selected Milvus, etcd, MinIO, and PyMilvus versions must be
  written to a compatibility report and lock file after an actual local compatibility test.
- `milvus-minio` and its volume are separate from the application MinIO that stores business
  documents. Milvus internal storage and etcd are not exposed to the host.
- Exact model, embedding, retrieval, quota, privacy, performance, and business-quality thresholds
  remain outside this plan unless an approved experiment has fixed them.
- Every task follows red-green-refactor: add a focused failing test, run it and observe the expected
  failure, implement the smallest complete behavior, rerun focused tests, then run the relevant
  regression slice.
- Do not claim completion if Docker, PostgreSQL, or Milvus integration tests were skipped. Record a
  blocked infrastructure gate instead.

## Confirmed Implementation Decisions

The user confirmed all eight implementation decisions below on 2026-07-28:

1. **Global identity plus tenant memberships (recommended):** keep one global `users` identity and
   create one `tenant_memberships` row per tenant. This permits a human to belong to multiple
   tenants without duplicating the login identity. A token selects one tenant per request.
2. **Case Handler resource scope (recommended):** a Case Handler may access a Case when they are its
   creator, its current assignee, or hold an active explicit `case` resource grant. Creation is a
   tenant-level capability; listing returns only the union of these authorized Cases.
3. **Reviewer and Audit Reader scope (recommended):** a Compliance Reviewer sees only assigned
   review Cases; an Audit / Risk Reader sees only Cases covered by an active explicit resource
   grant. Neither role receives tenant-wide Case access by default.
4. **Legacy columns (recommended expand/migrate/contract):** migration `0002` creates and backfills
   the new membership tables but temporarily retains nullable `users.tenant_id` and `users.role` as
   `legacy_*` columns. Runtime code must not read them. The physical removal is deferred until the
   final validation plan proves there are no references.
5. **Local authentication (recommended):** remove the universal `dev-token` path. A local-only
   script issues ordinary short-lived JWTs for seeded database users. Production and staging cannot
   enable this issuer through configuration.
6. **General configuration activation (recommended):** one System Administrator may activate a
   normal configuration version. Security-sensitive feature enablement, high-risk role/permission
   changes, and Kill Switch restoration require two distinct System Administrators.
7. **Global Kill Switch authority (recommended):** do not create a sixth human role. Global
   engage/restore requires separately bootstrapped
   `platform.kill_switch.engage`/`platform.kill_switch.restore` permissions on a human who also has
   the System Administrator role. Tenant administrators do not receive these permissions
   automatically.
8. **Operational audit visibility (recommended):** System Administrators may read redacted
   operational events needed to manage configuration, identity, health, and Kill Switches, but not
   Case-domain before/after content. System Administrators and Audit / Risk Readers may read
   tenant-scoped operational metrics. Audit / Risk Readers still require explicit Case resource
   scope for Case-domain audit.

These are approved implementation decisions. Any later change must update this plan and, where it
changes a durable architecture decision, its ADR before implementation.

## Current-State Gaps Covered by This Plan

- `users` stores one tenant and one legacy role; it cannot represent multi-role membership.
- `dependencies.py` uses a role hierarchy, so `admin` silently inherits unrelated business access.
- JWT requires a `role` claim and does not resolve current grants from PostgreSQL.
- the local `dev-token` returns a broad administrator without a database lookup; existing tests even
  allow demo authentication in production when configured.
- Case, document, workflow, review, retrieval, and audit routes pass untyped dictionaries and raw
  tenant/user IDs into services.
- tenant-scoped repository queries do not implement resource-scope filtering.
- existing `/api/v1/admin/audit-logs` makes tenant-wide audit content an administrator capability.
- public `/metrics` performs tenant-agnostic Case/review/document queries and can return raw
  exception text.
- `audit_logs` is called append-only but has no database trigger preventing UPDATE or DELETE.
- audit payloads have no centralized redaction contract.
- `tenants.config` is an unversioned text blob; feature flags are scattered environment booleans.
- there is no durable Kill Switch state machine or independent restoration approval.
- two competing Docker Compose definitions use different service names, credentials, and databases.
- both current Compose definitions use unpinned MinIO images and neither includes Milvus.
- the seed script creates legacy roles and complaint data but not the five role personas, multi-role,
  no-access, cross-tenant, or two-administrator security fixtures.

## Target Contracts

### Human authorization types

Create these stable types in `apps/api/app/security/types.py`:

```python
class ActorType(StrEnum):
    HUMAN = "human"
    SERVICE_ACCOUNT = "service_account"
    AGENT = "agent"
    SYSTEM = "system"


class HumanRole(StrEnum):
    CASE_HANDLER = "case_handler"
    COMPLIANCE_REVIEWER = "compliance_reviewer"
    KNOWLEDGE_MANAGER = "knowledge_manager"
    SYSTEM_ADMINISTRATOR = "system_administrator"
    AUDIT_RISK_READER = "audit_risk_reader"


class ResourceType(StrEnum):
    CASE = "case"
    POLICY = "policy"
    EXPERIENCE = "experience"
    TENANT = "tenant"


@dataclass(frozen=True, slots=True)
class AuthorizedActor:
    actor_id: UUID
    actor_type: ActorType
    user_id: UUID | None
    tenant_id: UUID
    membership_id: UUID | None
    roles: frozenset[HumanRole]
    direct_permissions: frozenset[str]
    correlation_id: str
```

`AuthorizedActor` contains identifiers and grants only. It never contains a Case body, document
text, password hash, token, or secret.

### Permission vocabulary

Create deterministic strings in `apps/api/app/security/permissions.py`. Plan 01 must implement and
enforce the currently reachable platform permissions:

```text
case.create
case.read
case.update
case.run
case.assign
case.reassign
case.escalate
attachment.upload
attachment.read
review.read
review.submit
policy.upload
policy.read
policy.approve
audit.read_operational
audit.read_case
operations.metrics.read
tenant.config.read
tenant.config.manage
tenant.identity.read
tenant.identity.manage
tenant.kill_switch.engage
tenant.kill_switch.restore
platform.kill_switch.engage
platform.kill_switch.restore
records.legal_hold.issue
records.legal_hold.release
```

Later plans add draft/export, experience, Agent tool, and retrieval permissions with their own
domain tests. Do not grant a permission merely because its constant exists.

The role policy is an explicit mapping, not an ordered hierarchy. Independent permissions such as
`case.assign` and Legal Hold capabilities are never implied by a broad role.

### Authorization service

Create `apps/api/app/security/authorization.py`:

```python
@dataclass(frozen=True, slots=True)
class ResourceRef:
    resource_type: ResourceType
    resource_id: UUID


class AuthorizationService:
    async def resolve_human_actor(
        self,
        *,
        user_id: UUID,
        tenant_id: UUID,
        correlation_id: str,
    ) -> AuthorizedActor:
        raise NotImplementedError

    async def require(
        self,
        actor: AuthorizedActor,
        permission: str,
        resource: ResourceRef | None = None,
    ) -> None:
        raise NotImplementedError

    async def authorized_case_ids(
        self,
        actor: AuthorizedActor,
    ) -> Select[tuple[UUID]]:
        raise NotImplementedError
```

Failure rules:

- invalid/missing token: `401`;
- authenticated but inactive user, tenant, or membership: `403`;
- tenant mismatch or missing resource grant: return `404` for object reads to avoid enumeration;
- prohibited action on an existing authorized resource: `403`;
- unsupported permission string: fail closed and emit a safe operational audit event.

### Four-eyes decision contract

Create a generic immutable decision object for platform administration. It is not reused to fake
business-specific Draft, policy, Evidence, or experience approvals.

```python
class ApprovalPurpose(StrEnum):
    HIGH_RISK_ACCESS_CHANGE = "high_risk_access_change"
    KILL_SWITCH_RESTORE = "kill_switch_restore"
    SECURITY_FEATURE_ENABLE = "security_feature_enable"


class ApprovalRequestStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class FourEyesApprovalService:
    async def propose(
        self,
        *,
        actor: AuthorizedActor,
        purpose: ApprovalPurpose,
        target_type: str,
        target_id: UUID,
        target_version: int,
        target_hash: str,
        expires_at: datetime,
    ) -> ApprovalRequest:
        raise NotImplementedError

    async def decide(
        self,
        *,
        actor: AuthorizedActor,
        request_id: UUID,
        decision: Decision,
        reason: str,
    ) -> ApprovalRequest:
        raise NotImplementedError
```

The service rejects:

- non-human actors;
- the proposer deciding their own request;
- duplicate decisions from the same user;
- stale target versions or content hashes;
- inactive/revoked memberships;
- a decision made after the request expires;
- approval when the actor lacks the required permission at decision time.

### Versioned configuration and Kill Switch

`ConfigurationVersion` rows are immutable. Activation changes an `ActiveConfiguration` projection
using compare-and-swap on `version`.

`KillSwitchState` supports:

```text
scope: global | tenant | feature
state: disengaged | engaged | restore_pending
```

`KillSwitchService.engage()` is an immediate single-authorized-human safety action.
`KillSwitchService.request_restore()` creates a four-eyes request. `restore()` succeeds only after
approval by a different active System Administrator and uses a version compare-and-swap. Every
transition appends `KillSwitchEvent` and `AuditLog` in the same PostgreSQL transaction.

### Audit contract

`AuditService.record()` accepts an `AuditEvent` DTO and participates in the caller's transaction; it
does not commit independently. A PostgreSQL trigger rejects UPDATE and DELETE on `audit_logs`.
`AuditRedactor` recursively removes configured secret/credential/token fields and rejects raw
complaint/document/query text fields rather than silently persisting them.

Case-domain audit records are returned only when the reader has `audit.read_case` plus Case resource
scope. System Administrators can read operational audit events using `audit.read_operational`, but
not Case before/after bodies.

## Task 1: Freeze the Security Baseline and Establish the Test Harness

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/tests/conftest.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_legacy_security_baseline.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/__init__.py`
- Modify: `aus-finops-ai-copilot/pyproject.toml`
- Modify: `aus-finops-ai-copilot/apps/api/pyproject.toml`
- Modify: `aus-finops-ai-copilot/tests/README.md`

**Interfaces and fixtures:**

- central `api_client` fixture;
- `make_actor()` for typed actors after Task 2;
- `jwt_for(user_id, tenant_id, expires_at)` helper with no role claim;
- `db_session` integration fixture using `TEST_DATABASE_URL`;
- pytest markers: `integration`, `postgres`, `milvus`, `docker`;
- tests must refuse to use a database name that does not end in `_test`.

- [ ] **Step 1: Write failing baseline tests**

Add tests proving the current system is unsafe relative to the target:

- `test_role_hierarchy_allows_admin_case_access_is_a_migration_gap`, marked
  `xfail(strict=True, reason="legacy migration gap: rank-based admin inherits Case access")`;
- `test_universal_dev_token_bypasses_database_is_a_migration_gap`, marked
  `xfail(strict=True, reason="legacy migration gap: universal local token bypasses actor lookup")`;
- `test_production_demo_auth_can_be_enabled_is_a_migration_gap`, marked
  `xfail(strict=True, reason="legacy migration gap: production can enable demo authentication")`;
- `test_audit_table_has_no_immutability_trigger_is_a_migration_gap`, marked
  `xfail(strict=True, reason="legacy migration gap: database permits audit mutation")`.

These strict expected failures document current behavior without normalizing it as correct behavior.

- [ ] **Step 2: Run the baseline**

Run:

```powershell
python -m pytest apps/api/tests/security/test_legacy_security_baseline.py -q
```

Expected: all four tests report strict `XFAIL`, not `XPASS`, and existing unit tests still collect.
If `pytest` is unavailable, install the locked development requirements before continuing; do not
skip the baseline.

- [ ] **Step 3: Add marker and database safety configuration**

Configure markers in both pytest configurations and document:

```powershell
python -m pytest -m "not integration and not milvus" -q
python -m pytest -m postgres -q
python -m pytest -m milvus -q
```

The integration fixture must abort if `TEST_DATABASE_URL` points to `copilot`, `finops`, or any
database lacking the `_test` suffix.

- [ ] **Step 4: Verify**

Run:

```powershell
python -m pytest apps/api/tests/security/test_legacy_security_baseline.py apps/api/tests/test_health.py -q
```

Expected: baseline gaps are explicit XFAILs; health tests retain their pre-migration result.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/tests aus-finops-ai-copilot/pyproject.toml aus-finops-ai-copilot/apps/api/pyproject.toml aus-finops-ai-copilot/tests/README.md
git commit -m "test: freeze legacy security baseline"
```

## Task 2: Add Typed Actors, Roles, Permissions, and Fail-Closed Policy

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/security/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/security/types.py`
- Create: `aus-finops-ai-copilot/apps/api/app/security/permissions.py`
- Create: `aus-finops-ai-copilot/apps/api/app/security/policy.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_permission_policy.py`
- Create: `aus-finops-ai-copilot/docs/adr/006-multi-role-tenant-authorization.md`

- [ ] **Step 1: Write failing unit tests**

Cover:

- each of the five roles is independent;
- System Administrator does not receive `case.read`, `attachment.read`, `review.read`, or
  `audit.read_case`;
- Case Handler does not receive review, policy approval, identity management, or Kill Switch
  permissions;
- direct permissions are checked separately from role permissions;
- `case.assign`, `case.reassign`, `case.escalate`, and Legal Hold are not inherited;
- unknown permission strings raise `UnknownPermissionError`;
- only `ActorType.HUMAN` can be an approval actor;
- role sets are immutable and support multi-role users without rank comparison.

Run:

```powershell
python -m pytest apps/api/tests/security/test_permission_policy.py -q
```

Expected: FAIL because the security package does not exist.

- [ ] **Step 2: Implement the types and policy**

Implement the contracts under “Target Contracts”. `policy.py` exposes:

```python
ROLE_PERMISSIONS: Mapping[HumanRole, frozenset[Permission]]

def has_base_permission(actor: AuthorizedActor, permission: Permission) -> bool:
    raise NotImplementedError

def require_human_actor(actor: AuthorizedActor) -> None:
    raise NotImplementedError
```

No numeric role rank, wildcard permission, `admin = all`, or string-prefix matching is allowed.

- [ ] **Step 3: Record the authorization ADR**

ADR 006 records:

- global user identity and tenant membership boundary;
- non-linear roles and independent permissions;
- Case resource-scope rules;
- trusted actor resolution;
- four-eyes invariants;
- local authentication policy;
- global Kill Switch authority;
- operational versus Case audit visibility;
- expand/migrate/contract treatment of legacy user columns;
- rejected alternatives: role hierarchy, token roles as truth, broad administrator, tenant-wide
  Python filtering, and universal dev bypass.

- [ ] **Step 4: Verify**

Run:

```powershell
python -m pytest apps/api/tests/security/test_permission_policy.py -q
python -m ruff check apps/api/app/security apps/api/tests/security/test_permission_policy.py
python -m mypy apps/api/app/security
```

Expected: all pass.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/security aus-finops-ai-copilot/apps/api/tests/security/test_permission_policy.py aus-finops-ai-copilot/docs/adr/006-multi-role-tenant-authorization.md
git commit -m "feat: define deterministic authorization policy"
```

## Task 3: Create the Expand-Phase Identity, Grant, Approval, Config, and Kill Switch Schema

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0002_platform_security_foundation.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_security_migration.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_audit_immutability.py`
- Create: `aus-finops-ai-copilot/docs/migrations/0002-platform-security-foundation.md`

**Database structures:**

Create:

- `tenant_memberships`
  (`membership_id`, `tenant_id`, `user_id`, `status`, `version`, timestamps);
- `membership_role_assignments`
  (`assignment_id`, `membership_id`, `role`, `status`, `granted_by`, `grant_request_id`,
  timestamps);
- `permission_grants`
  (`grant_id`, `membership_id`, `permission`, `status`, `expires_at`, `version`,
  `granted_by`, `grant_request_id`, timestamps);
- `resource_permission_grants`
  (`grant_id`, `membership_id`, `resource_type`, `resource_id`, `permission`, `status`,
  `expires_at`, `version`, `granted_by`, `grant_request_id`, timestamps);
- `approval_requests`
  (`request_id`, `tenant_id`, `purpose`, `target_type`, `target_id`, `target_version`,
  `target_hash`, `proposed_by`, `status`, `expires_at`, timestamps);
- `approval_decisions`
  (`decision_id`, `request_id`, `actor_id`, `decision`, `reason`, `actor_roles`,
  `decided_at`);
- `configuration_versions`
  (`configuration_version_id`, nullable `tenant_id`, `key`, `version`, `schema_version`,
  `payload`, `payload_hash`, `status`, `created_by`, timestamps);
- `active_configurations`
  (`active_configuration_id`, nullable `tenant_id`, `key`, `configuration_version_id`,
  `version`, timestamps);
- `kill_switch_states`
  (`kill_switch_id`, nullable `tenant_id`, `scope`, `feature_key`, `state`, `version`,
  `engaged_reason`, `engaged_by`, `restore_request_id`, timestamps);
- `kill_switch_events`
  (`event_id`, `kill_switch_id`, `from_state`, `to_state`, `reason`, `actor_id`,
  `approval_request_id`, `occurred_at`);
- `migration_runs`
  (`migration_run_id`, `revision`, `batch_key`, `input_count`, `output_count`,
  `checksum`, `status`, `details`, timestamps).

Add to `audit_logs`:

- `actor_type` non-null with backfill;
- `actor_membership_id`;
- `actor_roles` JSONB non-null default `[]`;
- `request_id`;
- `event_version` non-null default `1`;
- `data_classification` non-null default `operational`.

Add a PostgreSQL trigger function and trigger that raise on UPDATE or DELETE of `audit_logs`.

**Required constraints:**

- unique active membership per `(tenant_id, user_id)`;
- unique active role per `(membership_id, role)`;
- unique active direct grant per `(membership_id, permission)`;
- unique active resource grant per
  `(membership_id, resource_type, resource_id, permission)`;
- unique decision per `(request_id, actor_id)`;
- a trigger on `approval_decisions` rejects a decision whose actor matches
  `approval_requests.proposed_by`;
- unique config `(tenant_id, key, version)` with null-safe system scope;
- one active config projection per `(tenant_id, key)`;
- unique Kill Switch scope target;
- indexes begin with `tenant_id` for tenant-scoped lookup paths.

**Backfill mapping:**

```text
operator        -> case_handler
reviewer        -> compliance_reviewer
compliance_lead -> compliance_reviewer
admin           -> system_administrator
viewer/unknown  -> no role + migration exception record
```

Do not grant Legal Hold to migrated `compliance_lead`. Do not grant Case access to migrated `admin`.
Do not infer Knowledge Manager or Audit / Risk Reader.

Rename existing `users.tenant_id` and `users.role` to `legacy_tenant_id` and `legacy_role`, make them
nullable, and leave their old values intact for audit/reconciliation. Runtime removal happens later.

- [ ] **Step 1: Write migration tests**

Use a disposable `_test` PostgreSQL database and verify:

- upgrade from `0001` to `0002`;
- exact backfill counts and mappings;
- rerunning the data backfill helper produces the same counts/checksum;
- unknown role produces a migration exception, not an Audit Reader;
- administrator receives no Case grant;
- audit UPDATE and DELETE fail;
- downgrade refuses when new approval/audit data exists;
- downgrade succeeds only for a fixture with no post-migration business/audit events.

Run:

```powershell
python -m pytest apps/api/tests/integration/test_security_migration.py apps/api/tests/integration/test_audit_immutability.py -q
```

Expected: FAIL because revision `0002` does not exist.

- [ ] **Step 2: Implement migration and runbook**

The runbook records:

- preflight queries and counts;
- expected mapping;
- backfill batch checksum algorithm;
- retry behavior;
- forward-fix strategy;
- restricted development-only downgrade conditions;
- why old audit records are never deleted.

- [ ] **Step 3: Verify upgrade, retry, and guarded downgrade**

Run:

```powershell
python -m pytest apps/api/tests/integration/test_security_migration.py apps/api/tests/integration/test_audit_immutability.py -q
alembic -c apps/api/alembic.ini upgrade head
alembic -c apps/api/alembic.ini current
```

Expected: tests pass; current revision is `0002`.

- [ ] **Step 4: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/alembic/versions/0002_platform_security_foundation.py aus-finops-ai-copilot/apps/api/tests/integration aus-finops-ai-copilot/docs/migrations/0002-platform-security-foundation.md
git commit -m "feat: add platform security schema migration"
```

## Task 4: Add ORM Models and Tenant-Scoped Security Repositories

**Files:**

- Modify: `aus-finops-ai-copilot/apps/api/app/models/user.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/audit.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/security.py`
- Create: `aus-finops-ai-copilot/apps/api/app/models/configuration.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/security_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/repositories/configuration_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/audit_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/__init__.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_security_repository.py`

**Repository contracts:**

```python
class SecurityRepository:
    async def get_active_membership_context(
        self, *, user_id: UUID, tenant_id: UUID
    ) -> MembershipContext | None:
        raise NotImplementedError

    async def list_active_resource_grants(
        self, *, membership_id: UUID, permission: Permission
    ) -> Sequence[ResourceGrantRecord]:
        raise NotImplementedError

    async def lock_approval_request(
        self, *, request_id: UUID, tenant_id: UUID
    ) -> ApprovalRequest | None:
        raise NotImplementedError


class ConfigurationRepository:
    async def get_active(
        self, *, tenant_id: UUID | None, key: str
    ) -> ActiveConfigRecord | None:
        raise NotImplementedError

    async def compare_and_swap_active(
        self, *, expected_version: int, configuration_version_id: UUID
    ) -> bool:
        raise NotImplementedError
```

Every public repository method taking a tenant-owned identifier also requires `tenant_id`. Generic
`BaseRepository.get_by_id()` must not be used for authorization-sensitive reads.

- [x] **Step 1: Write failing tests**

Cover inactive membership, revoked/expired grants, cross-tenant IDs, multiple roles, and locking of
approval requests. Include a source test that forbids calls to `SecurityRepository.get_by_id()`.

Run:

```powershell
python -m pytest apps/api/tests/security/test_security_repository.py -q
```

Expected: FAIL because models and repositories do not exist.

- [ ] **Step 2: Implement models and repositories**

Use explicit enums/constraints matching migration `0002`. Do not use lazy relationship traversal to
make authorization decisions; repository methods return explicit projections.

- [ ] **Step 3: Verify**

Run:

```powershell
python -m pytest apps/api/tests/security/test_security_repository.py -q
python -m ruff check apps/api/app/models apps/api/app/repositories
python -m mypy apps/api/app/models apps/api/app/repositories
```

Expected: all pass.

- [ ] **Step 4: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/models aus-finops-ai-copilot/apps/api/app/repositories aus-finops-ai-copilot/apps/api/tests/security/test_security_repository.py
git commit -m "feat: add security domain persistence"
```

## Task 5: Replace Role Claims and the Universal Dev Token with Trusted Actor Resolution

**Files:**

- Modify: `aus-finops-ai-copilot/apps/api/app/config.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/dependencies.py`
- Create: `aus-finops-ai-copilot/apps/api/app/security/authentication.py`
- Create: `aus-finops-ai-copilot/apps/api/app/security/authorization.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_authentication.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_actor_resolution.py`
- Modify: `aus-finops-ai-copilot/apps/api/tests/test_health.py`

**Authentication contract:**

- JWT required claims: `iss`, `aud`, `sub`, `tenant_id`, `iat`, `exp`, `jti`;
- accepted algorithm is explicit from configuration;
- no token role is required or trusted;
- `sub` and `tenant_id` must be UUIDs;
- maximum local token lifetime is configuration-validated;
- staging/production startup fails if local token issuing or demo bypass is enabled;
- token secrets and decoded token bodies are never logged.

**FastAPI dependencies:**

```python
async def get_current_actor(
    credentials: HTTPAuthorizationCredentials,
    session: AsyncSession,
    correlation_id: str,
    authorization_service: AuthorizationService,
) -> AuthorizedActor:
    raise NotImplementedError

def require_permission(
    permission: Permission,
    *,
    resource_type: ResourceType | None = None,
    resource_param: str | None = None,
) -> Callable[[Request, AuthorizedActor], Awaitable[AuthorizedActor]]:
    raise NotImplementedError
```

Delete `_ROLE_HIERARCHY`, `_role_rank`, and `require_roles`. Remove the code path that returns a
hard-coded actor for `dev-token`.

- [x] **Step 1: Write failing tests**

Cover:

- valid token resolves roles and grants from the database;
- token role claim is ignored;
- a revoked role disappears on the next request without reissuing the token;
- inactive user, tenant, or membership is denied;
- cross-tenant token/resource is denied;
- expired/wrong issuer/wrong audience/malformed token is denied;
- universal `dev-token` is denied;
- staging/production rejects local issuer configuration;
- logging capture contains no bearer token or JWT body.

Run:

```powershell
python -m pytest apps/api/tests/security/test_authentication.py apps/api/tests/security/test_actor_resolution.py -q
```

Expected: FAIL under legacy authentication.

- [ ] **Step 2: Implement**

Use `AuthorizationService.resolve_human_actor()` for every request. Correlation ID comes from trusted
middleware state, not a model or request body.

- [ ] **Step 3: Remove obsolete XFAIL markers**

Convert the three authentication/role XFAILs from Task 1 into passing regression assertions.

- [ ] **Step 4: Verify**

Run:

```powershell
python -m pytest apps/api/tests/security/test_authentication.py apps/api/tests/security/test_actor_resolution.py apps/api/tests/test_health.py -q
python -m ruff check apps/api/app/config.py apps/api/app/dependencies.py apps/api/app/security
python -m mypy apps/api/app/config.py apps/api/app/dependencies.py apps/api/app/security
```

Expected: all pass; old test permitting production demo auth has been replaced by startup rejection.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/config.py aus-finops-ai-copilot/apps/api/app/dependencies.py aus-finops-ai-copilot/apps/api/app/security aus-finops-ai-copilot/apps/api/tests
git commit -m "feat: resolve trusted tenant actors from database"
```

## Task 6: Enforce Resource Scope Across Existing API and Domain Services

**Files:**

- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/case_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/document_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/workflow_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/review_repository.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/case_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/document_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/workflow_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/review_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/retrieval_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/cases.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/documents.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/workflow.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/reviews.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/retrieval.py`
- Modify: `aus-finops-ai-copilot/apps/api/tests/test_cases.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_router_authorization.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_resource_scope.py`

**Service signature rule:**

All user-facing service methods replace raw `tenant_id`, `actor_id`, and `actor_role` arguments with
one keyword-only `actor: AuthorizedActor`. They call `AuthorizationService.require()` before reading
or mutating business data.

Example:

```python
async def get_case(
    self,
    *,
    actor: AuthorizedActor,
    case_id: UUID,
) -> CaseResponse | None:
    raise NotImplementedError
```

List methods push authorized Case IDs into SQL. They must not fetch a tenant-wide list and filter in
Python.

**Legacy retrieval containment:**

Full Milvus retrieval is Plan 04. Until then:

- direct generic `historical_case` search is rejected;
- retrieval routes require an authorized Case scope;
- Case Facts and Policy semantics are not implemented here;
- old pgvector code is retained only as `legacy_reference` behind a disabled-by-default
  configuration and is not a fallback for later Milvus work.

- [x] **Step 1: Write failing authorization tests**

Cover:

- same-tenant but unauthorized Case returns `404`;
- cross-tenant Case returns `404`;
- Case Handler list contains only created, assigned, or explicitly granted Cases;
- System Administrator with only that role sees no Case and no attachment;
- Compliance Reviewer sees only assigned review Cases;
- Audit Reader with a grant can read but cannot update/run;
- Knowledge Manager cannot read Case documents;
- direct `historical_case` search returns `403`/feature-disabled and never calls the retrieval
  repository;
- service tests prove authorization is enforced even when service methods are called without the
  route layer.

Run:

```powershell
python -m pytest apps/api/tests/security/test_router_authorization.py apps/api/tests/integration/test_resource_scope.py -q
```

Expected: FAIL under broad tenant-scoped legacy reads.

- [x] **Step 2: Implement repository scoping and service authorization**

Use SQL joins/subqueries for creator, assignee, review assignment, and explicit grants. Preserve
different-Case parallelism; do not add Conversation/Turn locks in this plan.

- [x] **Step 3: Migrate route dependencies and tests**

Replace all `dict` access such as `current_user["tenant_id"]` with `AuthorizedActor` fields. Delete
local reviewer/admin helper functions.

- [x] **Step 4: Verify**

Run:

```powershell
python -m pytest apps/api/tests/test_cases.py apps/api/tests/test_workflow.py apps/api/tests/test_services_regressions.py apps/api/tests/security/test_router_authorization.py apps/api/tests/integration/test_resource_scope.py -q
rg -n "_ROLE_HIERARCHY|require_roles|current_user\\[|actor_role=\"operator\"|actor_role=\"admin\"" aus-finops-ai-copilot/apps/api/app
```

Expected: tests pass; `rg` returns no authorization-path matches.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/repositories aus-finops-ai-copilot/apps/api/app/services aus-finops-ai-copilot/apps/api/app/routers aus-finops-ai-copilot/apps/api/tests
git commit -m "feat: enforce tenant and resource authorization"
```

## Task 7: Implement Four-Eyes Administrative Access Changes

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/alembic/versions/0004_access_change_proposals.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/security.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/models/__init__.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/security_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/security_admin.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/four_eyes_approval_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/identity_admin_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/security_admin.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/dependencies.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_four_eyes_approval.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_identity_admin.py`

**API boundary:**

```text
POST /api/v1/security/access-change-requests
GET  /api/v1/security/access-change-requests/{request_id}
POST /api/v1/security/access-change-requests/{request_id}/decisions
```

Request bodies identify the target membership and proposed role/permission/resource-grant operation.
They do not accept `tenant_id`, actor ID, or actor role; those come from `AuthorizedActor`.
They must state an expiry no more than 24 hours in the future. To make the existing request hash
and CAS contract executable, Task 7 adds an immutable, request-linked normalized proposal record;
the second decision locks both records and applies only the exact stored proposal.

**All first-release access changes requiring two administrators:**

- grant/revoke any role;
- grant/revoke any independent permission;
- grant/revoke any resource permission;
- enable a security-sensitive tenant feature.

The second decision atomically applies the exact target version/hash and marks the request approved.
Stale targets fail with `409` and require a new request.

- [x] **Step 1: Write failing tests**

Cover self-approval, same user with multiple roles, non-human actor, second active administrator,
stale membership version, duplicate Celery/API retry, rejection, expiry, cross-tenant target, and
bootstrap behavior.

Run:

```powershell
python -m pytest apps/api/tests/security/test_four_eyes_approval.py apps/api/tests/security/test_identity_admin.py -q
```

Expected: FAIL because the services do not exist.

- [x] **Step 2: Implement domain services and thin routes**

Use row locks and compare-and-swap. The approval transaction appends the decision, applies the
target change, and writes audit together.

The ordinary API has no “force approve” or “bootstrap first admin” endpoint.

Implemented scope: role, independent permission and resource-permission grants/revocations.
The security-sensitive tenant feature activation remains in Task 9's versioned configuration
workflow and has no bypass through this API.

- [x] **Step 3: Verify**

Run:

```powershell
python -m pytest apps/api/tests/security/test_four_eyes_approval.py apps/api/tests/security/test_identity_admin.py -q
python -m ruff check apps/api/app/services/four_eyes_approval_service.py apps/api/app/services/identity_admin_service.py apps/api/app/routers/security_admin.py
```

Expected: all pass.

Actual verification on 2026-08-09: focused Task 7 tests `7 passed`; full PostgreSQL safety
integration suite `14 passed, 84 deselected`; non-integration API suite `83 passed, 14 deselected,
1 xfailed, 5 third-party deprecation warnings`; scoped Ruff check passed. The sole XFAIL is the
pre-existing Task 8 audit-redaction baseline, not a Task 7 pass.

- [ ] **Step 4: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/schemas/security_admin.py aus-finops-ai-copilot/apps/api/app/services/four_eyes_approval_service.py aus-finops-ai-copilot/apps/api/app/services/identity_admin_service.py aus-finops-ai-copilot/apps/api/app/routers/security_admin.py aus-finops-ai-copilot/apps/api/app/dependencies.py aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/tests/security
git commit -m "feat: enforce four-eyes access administration"
```

## Task 8: Make Audit Immutable, Redacted, and Scope-Aware

**Files:**

- Modify: `aus-finops-ai-copilot/apps/api/app/schemas/audit.py`
- Create: `aus-finops-ai-copilot/apps/api/app/security/audit_redaction.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/services/audit_service.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/repositories/audit_repository.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/audit.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/admin.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/health.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_audit_redaction.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_audit_scope.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_metrics_scope.py`
- Modify: `aus-finops-ai-copilot/apps/api/tests/integration/test_audit_immutability.py`

**Audit DTO:**

```python
@dataclass(frozen=True, slots=True)
class AuditEvent:
    tenant_id: UUID
    actor: AuthorizedActor | SystemActor
    action: str
    object_type: str
    object_id: str
    data_classification: AuditDataClassification
    before_summary: Mapping[str, JsonValue] | None
    after_summary: Mapping[str, JsonValue] | None
    metadata: Mapping[str, JsonValue]
    request_id: str | None
```

Forbidden keys include authorization headers, access/refresh tokens, passwords, secret keys, raw
complaint text, raw document/OCR text, raw retrieval query text, and hidden reasoning fields.
Unknown nested objects fail validation rather than using `str(object)`.

- [ ] **Step 1: Write failing tests**

Cover recursive redaction/rejection, immutability trigger, actor type/roles snapshot, transactional
rollback, System Administrator operational-only view, Audit Reader resource scope, cross-tenant
denial, tenant-scoped metrics, unauthenticated metrics denial, and no error text leakage.

Run:

```powershell
python -m pytest apps/api/tests/security/test_audit_redaction.py apps/api/tests/security/test_audit_scope.py apps/api/tests/security/test_metrics_scope.py apps/api/tests/integration/test_audit_immutability.py -q
```

Expected: FAIL under the legacy audit API.

- [x] **Step 2: Implement audit DTO/service and route**

Move audit reads to `/api/v1/audit`. Remove tenant-wide audit endpoints from `admin.py`. If a
temporary compatibility route remains, it delegates to the same permission checks and is marked
deprecated; it must not restore admin access.

`AuditService.record()` calls `flush()` only. The caller's SQL transaction owns commit/rollback.

Keep `/health` and dependency-name-only `/readiness` public for probes. Require
`operations.metrics.read` on `/metrics`, filter every business query by the actor's tenant, and
return only stable error codes such as `metrics_unavailable`; never return `str(exc)`. Global
cross-tenant aggregation is unavailable to ordinary tenant roles.

- [x] **Step 3: Update existing service audit calls**

Pass actor snapshots and safe summaries. Do not put complaint/document body in before/after fields.

- [x] **Step 4: Convert final audit XFAIL and verify**

Run:

```powershell
python -m pytest apps/api/tests/security/test_audit_redaction.py apps/api/tests/security/test_audit_scope.py apps/api/tests/security/test_metrics_scope.py apps/api/tests/integration/test_audit_immutability.py apps/api/tests/test_services_regressions.py -q
```

Expected: all pass; all Task 1 strict XFAIL security gaps have become passing assertions.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/schemas/audit.py aus-finops-ai-copilot/apps/api/app/security/audit_redaction.py aus-finops-ai-copilot/apps/api/app/services aus-finops-ai-copilot/apps/api/app/repositories/audit_repository.py aus-finops-ai-copilot/apps/api/app/routers aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/tests
git commit -m "feat: enforce immutable scoped audit"
```

## Task 9: Implement Versioned Configuration and Kill Switch State Machine

**Files:**

- Create: `aus-finops-ai-copilot/apps/api/app/schemas/configuration.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/configuration_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/services/kill_switch_service.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/configuration.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/routers/health.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_configuration_service.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_kill_switch.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_kill_switch_transaction.py`

**API boundary:**

```text
POST /api/v1/configuration/versions
POST /api/v1/configuration/versions/{id}/activate
GET  /api/v1/configuration/active/{key}
POST /api/v1/kill-switches/{scope}/{target}/engage
POST /api/v1/kill-switches/{scope}/{target}/restore-requests
POST /api/v1/kill-switches/{scope}/{target}/restore
GET  /api/v1/kill-switches
```

Tenant and actor are server-injected. A global scope requires an explicitly authorized platform
administrator identity; do not treat a tenant System Administrator as global.

- [ ] **Step 1: Write failing tests**

Cover immutable config versions, canonical payload hash, CAS conflict, System Administrator no
Case read side effect, immediate engage, restoration self-approval denial, restoration after a
second administrator's approval, inactive approver, transaction rollback, and readiness/operations
status without exposing secrets.

Run:

```powershell
python -m pytest apps/api/tests/security/test_configuration_service.py apps/api/tests/security/test_kill_switch.py apps/api/tests/integration/test_kill_switch_transaction.py -q
```

Expected: FAIL because services do not exist.

- [x] **Step 2: Implement configuration service**

Validate configuration by registered Pydantic schema per key. Unknown keys fail closed. Existing
environment booleans remain bootstrap/process settings only; target business features read active
database versions.

- [x] **Step 3: Implement Kill Switch**

Every operation entry point can call:

```python
await kill_switch_service.require_enabled(
    tenant_id=actor.tenant_id,
    feature_key="workflow.start",
)
```

Plan 01 wires this only to existing workflow start and legacy retrieval entry points. Later plans
wire their own feature boundaries.

- [x] **Step 4: Verify**

Run:

```powershell
python -m pytest apps/api/tests/security/test_configuration_service.py apps/api/tests/security/test_kill_switch.py apps/api/tests/integration/test_kill_switch_transaction.py apps/api/tests/test_health.py -q
```

Expected: all pass.

- [ ] **Step 5: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/app/models/configuration.py aus-finops-ai-copilot/apps/api/app/repositories/configuration_repository.py aus-finops-ai-copilot/apps/api/app/schemas/configuration.py aus-finops-ai-copilot/apps/api/app/services/configuration_service.py aus-finops-ai-copilot/apps/api/app/services/kill_switch_service.py aus-finops-ai-copilot/apps/api/app/routers/configuration.py aus-finops-ai-copilot/apps/api/app/routers/health.py aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/tests
git commit -m "feat: add versioned configuration and kill switches"
```

## Task 10: Establish the Cross-Plan Experiment and Statistical Evidence Contract

**Files:**

- Create: `aus-finops-ai-copilot/packages/evaluation/protocol/__init__.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/protocol/contracts.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/protocol/validation.py`
- Create: `aus-finops-ai-copilot/packages/evaluation/protocol/statistics.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/protocol/test_contracts.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/protocol/test_split_integrity.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/protocol/test_trial_and_selection_policy.py`
- Create: `aus-finops-ai-copilot/tests/evaluation/protocol/test_human_label_governance.py`
- Create: `aus-finops-ai-copilot/artifacts/evaluation/experiment-protocol.schema.json`
- Create: `aus-finops-ai-copilot/docs/evaluation/cross-plan-experiment-protocol.md`

**Interfaces:**

```python
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class DatasetSplitRole(StrEnum):
    TUNING = "tuning"
    LOCKED_HOLDOUT = "locked_holdout"
    HARD_SECURITY = "hard_security"
    CAPACITY = "capacity"
    BUSINESS_UAT = "business_uat"


class EvaluationArtifactRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    artifact_id: str
    sha256: str


class ExperimentDatasetManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    dataset_id: str
    dataset_version: str
    manifest_hash: str
    split_group_hashes: dict[DatasetSplitRole, tuple[str, ...]]
    governance_refs: tuple[EvaluationArtifactRef, ...]


class TrialPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    deterministic: bool
    pilot_variance_ref: EvaluationArtifactRef | None
    repetitions: int = Field(ge=1)
    seeds: tuple[int, ...]
    sampling_parameters: dict[str, int | float | str | bool]
    summary_statistics: tuple[str, ...]
    confidence_interval_method: str | None


class LatencyMeasurementPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    warmup_runs: int = Field(ge=0)
    measured_runs: int = Field(ge=1)
    measure_cold_path: bool
    measure_warm_path: bool
    workload_shape_ref: EvaluationArtifactRef
    resource_ceiling_ref: EvaluationArtifactRef
    invalid_run_reason_codes: tuple[str, ...]


class HumanLabelingPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    rubric_ref: EvaluationArtifactRef
    required_labeler_roles: tuple[str, ...]
    independent_judgment_required: bool
    adjudication_policy_ref: EvaluationArtifactRef
    agreement_metric: str


class CandidateSelectionPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    stopping_rule: str
    tie_break_order: tuple[str, ...]
    pareto_dimensions: tuple[str, ...]
    rejection_reason_codes: tuple[str, ...]


class ExperimentProtocol(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    protocol_version: str
    protocol_hash: str
    parameter_keys: tuple[str, ...]
    approved_candidate_space_ref: EvaluationArtifactRef
    split_manifest_ref: EvaluationArtifactRef
    grouping_keys: tuple[str, ...]
    primary_metrics: tuple[str, ...]
    secondary_metrics: tuple[str, ...]
    required_slices: tuple[str, ...]
    hard_gate_ids: tuple[str, ...]
    trial_policy: TrialPolicy
    latency_policy: LatencyMeasurementPolicy
    labeling_policy: HumanLabelingPolicy
    selection_policy: CandidateSelectionPolicy


class TrialSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    metric_id: str
    sample_count: int = Field(ge=0)
    estimate: float
    interval_lower: float | None
    interval_upper: float | None
    error_count: int = Field(ge=0)


class ProtocolViolation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    reason_code: str
    artifact_id: str | None


def validate_experiment_protocol(
    protocol: ExperimentProtocol,
    dataset: ExperimentDatasetManifest,
) -> tuple[ProtocolViolation, ...]: ...
```

- Consumes: the design Section 27 parameter list and Plan 01 versioned configuration/audit types.
- Produces: the mandatory schema, validation library and report envelope consumed by every Plan
  03–07 and Plan 09 evaluation, capacity and UAT runner. It creates no parameter decision and cannot
  activate configuration.

- [x] **Step 1: Write split-integrity and locked-holdout tests**

Require every sample to have exactly one split role. Group by the highest available Case,
attachment, source-version or source-document identity before splitting; reject Child/Parent/
derived artifacts whose source group crosses tuning and locked holdout. Require deterministic seed,
group hashes and rights/governance metadata. If the locked holdout is opened for tuning, mark that
dataset version invalid and require a new version instead of changing membership in place.

- [x] **Step 2: Write trial, latency and statistical-summary tests**

Require pre-registered parameter keys, candidate space, primary/secondary metrics, slices, hard
gates, stop and tie-break rules. Deterministic runs require exact ordered reproducibility.
Stochastic candidates require pilot-variance evidence plus explicit sampling settings, repeat count,
summary statistic and confidence-interval method. Latency/capacity protocols require warm-up,
cold/warm paths, measurement repetitions, workload shape, resource ceiling, stop conditions and
invalid-run handling. The contract contains no guessed production sample count, threshold or SLO.

- [x] **Step 3: Write human-label and selection-governance tests**

High-risk semantic labels require a versioned rubric, role-attributed independent judgment and
append-only disagreement/adjudication records. The same natural person cannot both modify the
candidate under review and solely adjudicate its disputed label. Reports must expose slice results,
variance/intervals, errors and missing rows. A hard security/legal/privacy/data-handling failure
always rejects the candidate; an average cannot override it. Pareto comparison occurs only among
candidates meeting approved quality and SLO gates, and records every rejected alternative.

- [x] **Step 4: Run tests and confirm failure**

```powershell
python -m pytest tests/evaluation/protocol -q
```

Expected: FAIL because the shared protocol contracts and validators do not exist.

- [x] **Step 5: Implement the protocol contracts and pure validators**

Implement content-free schema validation, source-group leakage detection, deterministic aggregate
calculation and signed report-envelope hashing. Candidate manifests—not library defaults—must supply
explicit sample/coverage targets, trial counts, approved thresholds and selection policy with their
pilot/governance evidence. Reports bind code, dependency, environment, dataset, corpus and
configuration hashes and cannot approve themselves.

- [x] **Step 6: Verify (commit deferred for required human review)**

```powershell
python -m pytest tests/evaluation/protocol -q
python -m packages.evaluation.protocol.validation --schema artifacts/evaluation/experiment-protocol.schema.json --self-test
python -m ruff check packages/evaluation/protocol tests/evaluation/protocol
python -m mypy packages/evaluation/protocol
```

Expected: all commands exit 0; no numerical model/retrieval/privacy/SLO decision is embedded in the
shared library or documentation.

```powershell
git add aus-finops-ai-copilot/packages/evaluation/protocol aus-finops-ai-copilot/tests/evaluation/protocol aus-finops-ai-copilot/artifacts/evaluation/experiment-protocol.schema.json aus-finops-ai-copilot/docs/evaluation/cross-plan-experiment-protocol.md
git commit -m "test: establish governed experiment protocol"
```

## Task 11: Select and Lock a Compatible Milvus Development Stack

**Files:**

- Create: `aus-finops-ai-copilot/scripts/milvus/check_compatibility.py`
- Create: `aus-finops-ai-copilot/scripts/milvus/candidates.json`
- Create after successful test: `aus-finops-ai-copilot/infrastructure/versions.env`
- Create after successful test: one report at
  `aus-finops-ai-copilot/artifacts/evaluations/milvus-compatibility/YYYYMMDDTHHMMSSZ.json`; the
  compatibility runner generates the UTC timestamp filename and writes its exact path into
  `infrastructure/versions.env`
- Create: `aus-finops-ai-copilot/tests/infrastructure/test_version_lock.py`
- Modify: `aus-finops-ai-copilot/.gitignore`
- Modify: `aus-finops-ai-copilot/tests/README.md`

**Purpose:**

This task does not guess versions. It turns the unconfirmed version choice into a reproducible
experiment and blocks Compose work until one exact set passes.

**Candidate input contract:**

`candidates.json` records candidate Milvus/etcd/MinIO/PyMilvus versions plus the URL and retrieval
date of the official compatibility/release evidence. Updating this file is a reviewed dependency
change.

**Compatibility checks:**

- Docker Desktop/engine and Compose availability;
- WSL2/backend information on Windows;
- CPU architecture and required instruction support;
- available memory and disk recorded, but no unapproved production SLO inferred;
- containers become healthy;
- PyMilvus connects;
- authentication and RBAC are supported;
- a temporary collection can be created;
- dense vector insert/search succeeds;
- built-in BM25 sparse function and hybrid RRF call succeeds;
- Strong consistency write/read succeeds;
- alias create/swap succeeds;
- cleanup succeeds.

- [x] **Step 1: Write failing lock tests**

`test_version_lock.py` verifies:

- no image tag is `latest`;
- all four component versions are exact;
- lock file hash matches the compatibility report;
- report contains all required smoke checks and `passed=true`;
- report records host/runtime facts without secrets.

Run:

```powershell
python -m pytest tests/infrastructure/test_version_lock.py -q
```

Expected: FAIL because there is no approved lock/report.

- [x] **Step 2: Implement the compatibility runner**

The runner accepts explicit candidate IDs, creates an isolated Compose project name, and never
reuses application MinIO or production data. It redacts passwords from command output/report.

- [x] **Step 3: Execute the gate**

Run:

```powershell
python scripts/milvus/check_compatibility.py --candidate all --write-report
```

Expected: at least one candidate fully passes. If Docker is unavailable—as it was during planning—
stop this infrastructure gate and report the exact missing prerequisite. Do not write a passing lock
or proceed to Task 12.

- [x] **Step 4: User approval checkpoint**

Present the passing candidate versions, official evidence, test output, and compatibility report to
the user. Only after explicit approval, write `infrastructure/versions.env` referencing the selected
report hash.

- [x] **Step 5: Verify and commit**

Run:

```powershell
python -m pytest tests/infrastructure/test_version_lock.py -q
```

Expected: PASS.

```powershell
git add aus-finops-ai-copilot/scripts/milvus aus-finops-ai-copilot/infrastructure/versions.env aus-finops-ai-copilot/artifacts/evaluations/milvus-compatibility aus-finops-ai-copilot/tests/infrastructure aus-finops-ai-copilot/tests/README.md aus-finops-ai-copilot/.gitignore
git commit -m "build: lock verified milvus development versions"
```

## Task 12: Consolidate Compose and Bootstrap Least-Privilege Milvus Accounts

**Files:**

- Modify: `aus-finops-ai-copilot/apps/api/requirements.txt`
- Create after clean Linux resolution:
  `aus-finops-ai-copilot/apps/api/requirements.lock.txt`
- Modify: `aus-finops-ai-copilot/apps/worker/requirements.txt`
- Create after clean Linux resolution:
  `aus-finops-ai-copilot/apps/worker/requirements.lock.txt`
- Modify: `aus-finops-ai-copilot/apps/api/Dockerfile`
- Modify: `aus-finops-ai-copilot/apps/worker/Dockerfile`
- Modify: `aus-finops-ai-copilot/apps/web/Dockerfile`
- Modify: `aus-finops-ai-copilot/apps/web/package.json`
- Modify: `aus-finops-ai-copilot/docker-compose.yml`
- Replace with forwarding documentation only:
  `aus-finops-ai-copilot/infrastructure/docker/docker-compose.yml`
- Modify: `aus-finops-ai-copilot/infrastructure/docker/init-db.sql`
- Modify: `aus-finops-ai-copilot/.env.example`
- Modify: `aus-finops-ai-copilot/apps/api/.env.example`
- Create: `aus-finops-ai-copilot/scripts/milvus/bootstrap_rbac.py`
- Create: `aus-finops-ai-copilot/scripts/milvus/verify_rbac.py`
- Create: `aus-finops-ai-copilot/tests/infrastructure/test_compose_contract.py`
- Create: `aus-finops-ai-copilot/tests/infrastructure/test_milvus_rbac.py`
- Create: `aus-finops-ai-copilot/tests/infrastructure/test_dependency_locks.py`

**Compose target:**

- one canonical root Compose file;
- retain application `minio` for business documents;
- add `milvus-etcd`, `milvus-minio`, and `milvus-standalone`;
- separate volumes: `minio_data`, `milvus_etcd_data`, `milvus_object_data`,
  `milvus_data`;
- etcd and `milvus-minio` have no host ports;
- Milvus binds `127.0.0.1:${MILVUS_HOST_PORT}`; the checked-in example uses `19530`, and local
  overrides remain environment configuration;
- no Milvus dependency is added to API readiness yet because retrieval is not active in Plan 01;
- all images are interpolated from the approved `infrastructure/versions.env`;
- no default password matching a production environment;
- Compose secrets are supplied from ignored local environment files.

**Dependency-lock target:**

- retain `requirements.txt` as the reviewed direct-dependency input and remove its duplicate Worker
  `openai` entry;
- resolve each Python service in a clean Python 3.12 Linux container and write every transitive
  package as exact `name==version` into its `requirements.lock.txt`;
- API and Worker Dockerfiles install only their lock file;
- the web package declares Node `22.x` and npm `10.x` engines;
- the web Dockerfile uses `npm ci`, never `npm install`;
- `package-lock.json` remains the Node dependency truth;
- dependency-lock tests build clean dependency stages twice and compare installed package/version
  manifests.

**Milvus RBAC target:**

Create:

```text
svc_retrieval_service       -> milvus_retrieval_reader
svc_milvus_worker           -> milvus_index_writer
svc_milvus_collection_admin -> milvus_admin
```

At this stage the admin creates roles/accounts and grants only the database-level prerequisites.
Plan 04 grants collection-family-specific permissions when versioned physical collections exist.
Do not grant `*` or a global administrator role to reader/writer accounts.

Verification must prove:

- reader can connect but cannot create, insert, upsert, or delete;
- writer can connect but cannot create/drop collections or perform vector Search;
- admin can manage a temporary validation collection;
- application API container receives only reader credentials;
- ordinary Worker, Dispatcher, frontend, and Agent code receive no Milvus credentials;
- `milvus-minio` cannot access application buckets/volume.

- [ ] **Step 1: Write failing Compose/RBAC/dependency tests**

Run:

```powershell
python -m pytest tests/infrastructure/test_compose_contract.py tests/infrastructure/test_milvus_rbac.py tests/infrastructure/test_dependency_locks.py -q
```

Expected: FAIL because Milvus services/accounts are absent, duplicate Compose remains, Dockerfiles
do not consume complete locks, and the web image uses `npm install`.

- [ ] **Step 2: Generate and verify dependency locks**

For API and Worker independently:

1. start from the exact `python:3.12-slim` base used by the Dockerfile;
2. install the direct `requirements.txt`;
3. run `python -m pip check`;
4. write the sorted `python -m pip freeze --all` result to the matching lock file;
5. build a fresh container that installs only the lock;
6. rerun `pip check` and compare the installed manifest.

For Web, run `npm ci`, `npm run type-check`, and `npm run build` from a clean Node 22 container.
Do not change application/library versions merely to silence unrelated tests; dependency changes
outside Milvus/PyMilvus require a separate reviewed diff and regression evidence.

- [ ] **Step 3: Modify Compose and environment contracts**

The old `infrastructure/docker/docker-compose.yml` must no longer define a second stack. Replace its
content with a short migration notice and exact command pointing to the root Compose file; do not
leave two runnable sources of truth.

`init-db.sql` stops advertising PostgreSQL as the active vector search system. Do not drop the
vector extension in this plan; Plan 04 controls pgvector provider retirement after baseline
comparison.

- [ ] **Step 4: Implement idempotent RBAC bootstrap**

Running `bootstrap_rbac.py` twice produces the same accounts, role bindings, and grants. Password
rotation updates credentials without logging them.

- [ ] **Step 5: Start and verify**

Run:

```powershell
docker compose --env-file infrastructure/versions.env config
docker compose --env-file infrastructure/versions.env up -d db redis minio minio-init milvus-etcd milvus-minio milvus-standalone
python scripts/milvus/bootstrap_rbac.py
python scripts/milvus/verify_rbac.py
python -m pytest tests/infrastructure/test_compose_contract.py tests/infrastructure/test_milvus_rbac.py tests/infrastructure/test_dependency_locks.py -q
```

Expected: all services healthy and all negative-permission checks pass.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/api/requirements.txt aus-finops-ai-copilot/apps/api/requirements.lock.txt aus-finops-ai-copilot/apps/worker/requirements.txt aus-finops-ai-copilot/apps/worker/requirements.lock.txt aus-finops-ai-copilot/apps/api/Dockerfile aus-finops-ai-copilot/apps/worker/Dockerfile aus-finops-ai-copilot/apps/web/Dockerfile aus-finops-ai-copilot/apps/web/package.json aus-finops-ai-copilot/apps/web/package-lock.json aus-finops-ai-copilot/docker-compose.yml aus-finops-ai-copilot/infrastructure/docker aus-finops-ai-copilot/.env.example aus-finops-ai-copilot/apps/api/.env.example aus-finops-ai-copilot/scripts/milvus aus-finops-ai-copilot/tests/infrastructure
git commit -m "build: add isolated milvus development infrastructure"
```

### Task 12 Implementation Result (2026-08-10)

Implemented the canonical Compose stack, exact Python dependency locks, reproducible Node 22
build, and idempotent Milvus RBAC bootstrap/verification scripts. The focused infrastructure
suite passed `8 passed`; both API and Worker images built from their lock files and passed
`pip check`; the clean Node 22 install completed type checking and production build.

The prior live Milvus bootstrap and negative-permission verification completed successfully.
This session could start healthy Milvus services, but could not repeat that live check because
the existing persistent Milvus authentication state predates the newly recreated ignored local
`.env` file. The old root and service-account credentials are intentionally unrecoverable.
No Milvus volume, account, or collection was reset merely to make a check pass. Before the next
live RBAC check, provide the original local credentials or explicitly authorize resetting the
development-only Milvus authentication state after confirming it contains no data to retain.

The full repository Ruff gate remains a pre-existing debt (`55` findings in legacy API/Worker
files outside this task). Ruff passes for `scripts/milvus` and `tests/infrastructure`.

## Task 13: Seed Real Security Personas and Issue Local-Only Ordinary JWTs

**Files:**

- Modify: `aus-finops-ai-copilot/scripts/seed.py`
- Create: `aus-finops-ai-copilot/scripts/bootstrap_tenant.py`
- Create: `aus-finops-ai-copilot/scripts/issue_local_token.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/integration/test_security_seed.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/security/test_local_token_issuer.py`
- Modify: `aus-finops-ai-copilot/docs/runbooks/local-development.md`

**Seed identities per development tenant:**

- Case Handler;
- Compliance Reviewer;
- Knowledge Manager;
- two distinct System Administrators;
- Audit / Risk Reader;
- one multi-role user;
- one active membership with no role;
- a user belonging to two tenants;
- explicit Case grants demonstrating allowed and denied resources.

Use synthetic complaints only. Do not treat seed policy/history documents as approved knowledge.

**Bootstrap contract:**

`bootstrap_tenant.py` is the only path for the initial two administrators in a newly created
development tenant. It:

- requires an explicit tenant ID and two distinct existing human user IDs;
- refuses staging/production;
- creates memberships/roles idempotently;
- appends an immutable `tenant.security_bootstrapped` audit event;
- prints identifiers but no tokens/passwords.

**Local token contract:**

`issue_local_token.py`:

- refuses non-local environment;
- requires an existing active user and membership;
- emits a short-lived ordinary JWT with no role claims;
- defaults output to the console only;
- never writes a token into a committed file;
- supports explicit tenant selection for a multi-tenant user.

- [ ] **Step 1: Write failing tests**

Cover idempotent seed counts, two distinct administrators, cross-tenant persona, no-role persona,
multi-role persona, explicit Case grants, bootstrap audit, production refusal, and token claim set.

Run:

```powershell
python -m pytest apps/api/tests/integration/test_security_seed.py apps/api/tests/security/test_local_token_issuer.py -q
```

Expected: FAIL under the legacy seed and dev token.

- [ ] **Step 2: Implement scripts and update runbook**

Document exact commands for migration, seed, token issue, and role-specific API checks.

- [ ] **Step 3: Verify**

Run:

```powershell
python scripts/seed.py
python scripts/seed.py
python -m pytest apps/api/tests/integration/test_security_seed.py apps/api/tests/security/test_local_token_issuer.py -q
```

Expected: second seed is idempotent; tests pass.

- [ ] **Step 4: Commit**

```powershell
git add aus-finops-ai-copilot/scripts/seed.py aus-finops-ai-copilot/scripts/bootstrap_tenant.py aus-finops-ai-copilot/scripts/issue_local_token.py aus-finops-ai-copilot/apps/api/tests aus-finops-ai-copilot/docs/runbooks/local-development.md
git commit -m "feat: seed scoped development security personas"
```

### Task 13 Implementation Result (2026-08-10)

Replaced the obsolete legacy-user seed with deterministic, synthetic tenant, identity, membership,
role, Case, and resource-grant data. The seed does not create administrator roles: only
`bootstrap_tenant.py` creates the two initial administrator assignments and its single immutable
audit event. `issue_local_token.py` issues a 15-minute identity-only JWT only for an active local
membership and requires tenant selection for a multi-tenant identity.

Focused PostgreSQL integration and JWT/authentication regression tests passed `15 passed`.
The development database was migrated to `0005 (head)`, seeded twice, bootstrapped twice, and
issued one local token without displaying or persisting token material. The only warnings are six
third-party `python-jose` UTC deprecation warnings.

## Task 14: Update Architecture Navigation and Run the Plan 01 Gate

**Files:**

- Modify: `aus-finops-ai-copilot/docs/adr/006-multi-role-tenant-authorization.md`
- Modify: `aus-finops-ai-copilot/READING_GUIDE.md`
- Modify: `aus-finops-ai-copilot/README.md`
- Create: `aus-finops-ai-copilot/artifacts/validation/plan-01-security-foundation.md`

Update ADR 006 only with implementation consequences and links to the final validation artifact.
Do not rewrite the user-approved decision during validation.

- [ ] **Step 1: Run source-level safety checks**

Run:

```powershell
rg -n "_ROLE_HIERARCHY|require_roles|Bearer dev-token|DEMO_AUTH_TOKEN|role.*claim" aus-finops-ai-copilot/apps/api
rg -n "minio/minio:latest|minio/mc:latest|image:.*latest" aus-finops-ai-copilot/docker-compose.yml
rg -n "milvus.*password|Authorization: Bearer|SECRET_KEY=" aus-finops-ai-copilot/artifacts aus-finops-ai-copilot/docs
```

Expected:

- no legacy authorization or universal dev token path;
- no `latest` image;
- no committed secrets/tokens.

- [ ] **Step 2: Run unit and static gates**

Run:

```powershell
python -m pytest -m "not integration and not milvus and not docker" -q
python -m ruff check apps/api/app apps/api/tests scripts
python -m mypy apps/api/app
npm --prefix apps/web ci
npm --prefix apps/web run type-check
npm --prefix apps/web run build
```

Expected: all pass.

- [ ] **Step 3: Run PostgreSQL security integration gates**

Run:

```powershell
python -m pytest -m postgres -q
```

Expected: migration, tenant isolation, resource scope, audit immutability, approval transaction, and
Kill Switch transaction tests pass.

- [ ] **Step 4: Run Docker and Milvus gates**

Run:

```powershell
docker compose --env-file infrastructure/versions.env config
docker compose --env-file infrastructure/versions.env ps
python -m pytest -m "docker or milvus" -q
```

Expected: all pass. A missing Docker runtime is a blocking result, not a skip accepted as success.

- [ ] **Step 5: Run endpoint security matrix**

Using the seeded ordinary JWTs, verify and record:

| Scenario | Expected |
|---|---|
| Case Handler reads authorized Case | 200 |
| Case Handler reads same-tenant unauthorized Case | 404 |
| Cross-tenant Case ID | 404 |
| System Administrator reads Case body | 404 |
| System Administrator reads operational audit | 200 |
| Audit Reader reads granted Case audit | 200 |
| Audit Reader mutates Case | 403 |
| Knowledge Manager reads Case attachment | 404 |
| One administrator self-approves access change | 409/403 |
| Different second administrator approves exact version | success |
| One administrator engages Kill Switch | success |
| Same administrator restores Kill Switch | rejected |
| Different administrator restores approved version | success |
| Non-human actor submits approval | rejected |
| Universal `dev-token` | 401 |

- [ ] **Step 6: Write validation artifact**

Record:

- exact commit SHA;
- commands and actual exit codes;
- test counts;
- migration before/after counts and checksum;
- Milvus compatibility report link/hash;
- known remaining design items assigned to Plans 02–09;
- no claim that retrieval, Evidence, six-Agent orchestration, Draft gates, or experience publishing is
  implemented.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/docs/adr/006-multi-role-tenant-authorization.md aus-finops-ai-copilot/READING_GUIDE.md aus-finops-ai-copilot/README.md aus-finops-ai-copilot/artifacts/validation/plan-01-security-foundation.md
git commit -m "docs: record platform security foundation validation"
```

### Task 14 Validation Result (2026-08-10)

Navigation documentation and ADR implementation-status links were updated. The validation artifact
is `aus-finops-ai-copilot/artifacts/validation/plan-01-security-foundation.md`.

Actual gates: non-integration `126 passed, 20 deselected`; PostgreSQL security integration `19
passed`; focused Task 12/13 checks passed; clean API/Worker lock builds, `pip check`, Node 22
build, and healthy Compose services passed. The frontend no longer sends a fixed bearer token, and
its focused regression passed `2 passed`; its fixed Node 22 Docker build passed after a
`.dockerignore` excluded host dependencies. A real API matrix with ordinary seeded local JWTs
confirmed Case, tenant, administrator, audit, mutation, and universal-token boundaries; the
current baseline has no Case-attachment read endpoint, which remains owned by Plan 03. The real
runtime marker now selects
`test_milvus_runtime.py`, but fails with `UNAUTHENTICATED` against persisted Milvus credentials, so
Plan 01 is not declared complete. Live Milvus RBAC recheck remains unavailable until the original
persisted development credentials are restored or the user approves a development-only
authentication reset after confirming data retention.

### Task 14 Final Self-Check Result (2026-08-11)

The user approved a reset limited to the development-only Milvus authentication volumes. After
recreating those volumes, running the idempotent RBAC bootstrap, and verifying negative
permissions, the live marker gate passed: `1 passed, 145 deselected`. The final static checks also
passed: Ruff reported no findings and Mypy reported no issues in `75` API source files. Final test
evidence is `129 passed, 17 skipped, 6 warnings` for the full suite and `19 passed, 127 deselected`
for the isolated PostgreSQL gate. Compose configuration and service health were verified using the
ignored local `.env` together with `infrastructure/versions.env`.

Plan 01 implementation self-check is complete. This is not authorization to begin Plan 02: the
next action is the user-required human review of this phase.

## Plan 01 Exit Criteria

Plan 01 is complete only when all of the following are evidenced:

- the five human roles are multi-valued and non-linear;
- permissions and resource scope are recalculated from PostgreSQL on each request;
- System Administrator has no default Case/business-content access;
- migrated legacy administrator users receive no Case grants;
- all existing user-facing services accept `AuthorizedActor`, not raw actor/tenant strings;
- same-tenant unauthorized and cross-tenant object reads are denied without enumeration;
- high-risk access change and Kill Switch restoration require two distinct active human
  administrators;
- the universal dev token and production-enableable demo bypass are gone;
- immutable audit is enforced by PostgreSQL and payloads follow the redaction contract;
- normal configuration versions are immutable and activation uses compare-and-swap;
- engaging a Kill Switch is immediate and restoring it is independently approved;
- migration upgrade, retry, checksum, and guarded rollback behavior is tested;
- one canonical development Compose file exists;
- verified, exact Milvus stack versions are locked without `latest`;
- application MinIO and Milvus internal MinIO are separate services and volumes;
- Milvus service accounts exist with verified negative permission tests;
- all focused, regression, integration, security, and infrastructure commands have actual passing
  output in the validation artifact.

## Explicit Deferrals

The following remain deliberately unimplemented after Plan 01:

- Conversation/Turn concurrency, Run attempts, Checkpointer, Outbox, and Dispatcher;
- attachment parsing limits, full-Case scan, Evidence Ledger, OCR trust, and Evidence state machine;
- Milvus collection schemas, aliases, indexing jobs, Milvus Worker, hybrid retrieval, reranking,
  Retrieval Bundles, and PostgreSQL hydration;
- Tool Gateway and six-Agent workflow;
- versioned Drafts, Citation/Compliance gates, approval/export;
- tenant historical experience privacy processing, dual review, publishing, retrieval, and
  withdrawal;
- retention periods, quota values, automatic deletion, and capacity thresholds; until Plan 09
  evaluates and approves them, no destructive retention worker is enabled;
- role-specific web workspaces;
- production deployment/migration/cutover topology.

They are owned by Plans 02–09 and must not be presented as complete.

## Self-Review Checklist

- [x] User confirmed all eight implementation decisions at the top of this plan on 2026-07-28.
- [ ] Every new table has tenant scope, uniqueness, version/CAS behavior, and an audit story.
- [ ] Every high-risk action distinguishes actor, role, permission, resource scope, and human
      separation of duties.
- [ ] No service account or Agent can become an approval actor.
- [ ] No role hierarchy, wildcard admin, token role truth, or universal local bypass remains.
- [ ] All changed service signatures and their callers/tests are enumerated.
- [ ] The migration preserves legacy values and new audit history.
- [ ] Milvus versions are selected by evidence and a passing test, not a placeholder/default.
- [ ] Compose storage and credentials preserve application/Milvus separation.
- [ ] Plan 01 does not claim later domain features.
- [ ] Validation requires actual infrastructure output; missing Docker cannot be called “passed”.
