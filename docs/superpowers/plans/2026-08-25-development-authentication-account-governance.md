# Development Authentication and Account Governance Plan

**Status:** design approved; implementation requires this plan's review.

**Goal:** replace the development JWT handoff with a real development login and registration experience,
while preserving tenant isolation, non-hierarchical RBAC, immutable audit and System Administrator
separation from Case content.

## Scope and Boundaries

- Applies only to `aus-finops-ai-copilot-greenfield/` and `development`.
- Login and registration never activate Agent, export, Milvus Alias or historical-experience capabilities.
- Production/staging rejects local credential, invite and local-session issuance.
- `System Administrator` manages identity but receives no implicit business-content capability.
- All elevation, revocation and restoration of roles, direct permissions and resource grants remains a
  two-different-person System Administrator approval. No bootstrap, Agent or service account may approve.
- Registration consumes a one-time or limited-use invitation atomically and creates only `case_handler`.

## Phase 1: Account and Session Foundation

1. Add a migration for credential records, password-history/revocation metadata, opaque sessions, tenant
   invitations, role applications and append-only governance events. Add tenant-leading indexes and unique
   constraints that prevent duplicate active credentials, invite consumption and pending applications.
2. Build Account, Invitation, Session and Role Application Domain Services. Inputs use normalised identifiers;
   passwords use a modern memory-hard password hash; invitation and session secrets are stored as verifiers,
   never logs or audit payloads.
3. Define versioned development security settings for password policy, session idle/absolute policy, invite
   lifetime/use limit, rate limiting and lockout. Do not replace `900` with a guessed magic number.
4. Add API routes for login, logout, registration, session selection and current-session projection. Login
   errors are non-enumerating. Account suspension, credential revocation and tenant/membership changes revoke
   all affected sessions immediately.
5. Retire the normal use of `bootstrap_local_operator.py --issue-token`; preserve a tightly scoped migration
   compatibility test until the Web login route has replaced it.

**Tests:** duplicate/racing registration, expired/revoked/exhausted invite, wrong-tenant resistance,
credential and invitation secret non-persistence, login enumeration resistance, session fixation/CSRF/origin,
logout/revocation, inactive user/membership rejection and staging/production hard rejection.

## Phase 2: Identity Governance

1. Add System Administrator-only tenant account list/detail/create/invite/deactivate/restore operations.
2. Implement role-application submission, two-person decision workflow and append-only audit. Enforce the
   applicant/proposer/approver separation and bind approval to membership version and requested role set.
3. Permit immediate security suspension, but require a fresh two-person request for restoration. Never hard
   delete users, memberships, roles, approvals or audit history.
4. Extend API session projection with safe identity-management capabilities only; do not expose credentials,
   session values, invite secrets, Case grants or approval authority to the browser.

**Tests:** an administrator has no Case content access; a case handler cannot list users or mint invitations;
one administrator cannot self-approve or complete both decisions; role changes invalidate active sessions;
two tenants cannot list, invite or modify one another's identities; audit is append-only and redacted.

## Phase 3: Web Login and Management Workflows

1. Render a standalone login/register layout before `AppShell`. Redirect an unauthenticated user to login and
   only load protected navigation after server session validation.
2. Add accessible login, registration and active-tenant selection flows. Registration displays no Tenant
   existence information beyond a generic invalid-or-unavailable code result.
3. Add an administrator identity workspace for user search/detail, invitation creation, deactivation and
   pending role applications. High-risk decisions show their immutable target/version and approval state.
4. Remove the terminal-token instructions from normal Chinese usage flow. Keep an explicit development-only
   bootstrap procedure for the first administrator.

**Tests:** Playwright/Axe login/register/logout flow; cookie not accessible to JavaScript; all five roles see
only permitted navigation; management pages do not expose Case content; 390x844 and desktop layouts; failed
login/register states remain clear without leaking tenant or account existence.

## Phase 4: Migration and Verification

1. Create a repeatable development bootstrap that creates the first tenant and first System Administrator
   only through an explicit one-time command and writes a bootstrap audit event.
2. Migrate the existing local operator only through a reversible forward migration; preserve its user and
   membership IDs where possible, invalidate old bridge sessions, and provide a rollback/forward recovery note.
3. Run focused unit, PostgreSQL integration, API contract, BFF, Web lint/type/build and browser tests. Record
   actual commands and results in `测试记录.md`; record any failure and its resolution in `错误记录.md`.

## Explicit Implementation Decisions Still Needed

Before Phase 1 code is enabled, the development security configuration must specify the exact password policy,
session idle/absolute limits, invite expiry/use count, login throttle/lockout and first-administrator bootstrap
secret delivery. These are implementation security parameters, not assumptions to hide in source code.

## Completion Criteria

- Opening the Web unauthenticated consistently shows login.
- An invitation-based registration results only in `case_handler` for the intended tenant.
- Normal development login does not require a manually issued 15-minute token.
- Tenant and role elevation attacks, self-approval, token/cookie leakage and Case-content access by System
  Administrator are rejected by deterministic tests.
- The system remains `not_ready_for_feature_activation` until all existing unrelated gates are satisfied.
