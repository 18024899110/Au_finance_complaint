# Role-Aware Web Workspaces and Review UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

Repository collaboration rules override the recommendation above: do not use subagents unless the
user explicitly approves them. Do not begin execution until the user has approved this plan, all
nine plans, and the final cross-plan review.

**Goal:** Replace the legacy Case detail/polling UI with an accessible role-aware Agent Workspace
and dedicated human review, knowledge, administration, and audit workspaces that consume only the
governed APIs and projections established by Plans 01–07.

**Architecture:** Next.js remains a presentation client: PostgreSQL-backed domain APIs remain the
authority for scope, locks, versions, approvals, export gates and Kill Switches. A typed client
generated from the Plan 08 additive OpenAPI artifact, a local-development-only HttpOnly session
bridge, and a cursor-resumable SSE transport feed React Query caches. Page composition is
capability-based for
non-linear multi-role users, while every route avoids requesting unauthorized content and treats
backend `403/404/409/412/423/410` responses as authoritative.

**Tech Stack:** Next.js 15 App Router, React 19, TypeScript 5 strict mode, TanStack Query 5, Axios
only for non-streaming browser-to-BFF calls, Fetch Streams for SSE, React Hook Form, Zod, Radix UI,
Tailwind CSS 3, existing Lucide/sonner components, OpenAPI-generated TypeScript types, Vitest,
Testing Library, MSW, Playwright, axe-core, and the versioned Plan 08 OpenAPI contract.

## Global Constraints

- Run Python, Alembic, Docker, npm, and test commands from `aus-finops-ai-copilot/` unless a task
  explicitly says otherwise. Run Git commands whose pathspec starts with `aus-finops-ai-copilot/`
  from the workspace root; switch directories explicitly instead of relying on an implicit cwd.
- The design specification
  `docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`, approved
  Plans 01–07, ADRs and `AGENTS.md` are the Source of Truth. Existing Web pages and
  `apps/web/src/lib/api.ts` describe the legacy baseline only.
- The Web application never becomes an authorization boundary. Backend `AuthorizedActor`, tenant/
  resource scope, state machines, CAS, immutable versions, four-eyes rules and export gates decide.
- A user may hold multiple non-linear roles. Navigation is the union of current capabilities, but
  the same natural person still cannot satisfy two required approval stages.
- The System Administrator workspace must not request, cache, render, prefetch or expose Case,
  Evidence, Draft, policy body, experience body or customer content.
- Knowledge Manager pages receive policy/official metadata and sanctioned sanitized experience
  projections only. They never request source Case data or privacy-review support material.
- Compliance Reviewer pages request source Case/body only for an assigned and currently authorized
  review object. Review access and source comparison are audited by the backend.
- Audit/Risk Reader is read-only and sees only explicitly granted tenants/resources/fields. The UI
  provides no mutation control and does not infer global visibility from the role label.
- One Case has one long-lived main Conversation. One Conversation has at most one active Turn;
  inputs disable immediately and there is no client-side or server-side message queue.
- Every viewer of the same Conversation reflects the backend active-Turn lock. Different Cases may
  continue independently.
- Attachments block first execution until all current attachments are `ready` or
  `ready_with_warning`; `failed`/`quarantined` show governed remediation, not a bypass button.
- The Web client does not calculate business readiness from raw flags. It renders reason-coded
  precondition/permission projections returned by domain services.
- SSE carries business events only, never hidden reasoning, complete prompts/context, raw retrieved
  text, vectors, credentials or arbitrary Worker traces. Cursor resume uses persisted event IDs.
- SSE disconnect never cancels a Run. Reconnect/backfill restores state, then authoritative REST
  snapshots reconcile the cache.
- Run cancellation is cooperative and displays `cancelling` until a terminal backend event.
  Technical retry creates a new Run for the same terminal Turn; browser refresh never duplicates it.
- Drafts, Evidence, Citations, Findings, approvals and exports are immutable/version-bound views.
  UI edits include exact expected version/hash and do not update records optimistically as truth.
- Every Draft change, including human edits and repair, requires a new full Citation/Compliance
  evaluation. The UI never offers “approve with edits”.
- Unapproved or invalidated Drafts have no copy/download/export control. Copy interception and
  disabled selection are UX friction only; backend export/download denial remains authoritative.
- Approved export uses authenticated application streaming for exact DOCX/PDF artifacts. The
  browser never receives a raw object-store URL and the system does not automatically send output.
- Historical experience is displayed in a separate internal-reference panel labelled
  `NON_AUTHORITATIVE_TENANT_EXPERIENCE`; it cannot appear in the external Draft/export surface,
  Evidence/Citation controls or policy panels.
- Case Handler can choose `auto` or `disabled` for historical experience for the current Turn only;
  the model cannot change the selection and feature/Kill Switch gates override it.
- Ordinary Web code has no generic retrieval/search route, Collection picker, scope field, filter,
  Top-K control, arbitrary SQL/HTTP/file capability, Milvus credential or direct object-store key.
- Legacy `POST /retrieval/search`, `historical_case` upload, old mutable review actions, Run
  snapshots, 5-second workflow polling, universal `dev-token`, LangSmith links and mojibake copy
  are removed from active UI paths rather than visually hidden.
- Browser authentication in this development plan uses ordinary short-lived JWTs minted by Plan
  01 for seeded users. A local-only Web session bridge stores the supplied JWT in an HttpOnly,
  SameSite=Strict cookie; it cannot mint tokens or exist in non-local startup mode.
- The BFF strips caller-supplied authorization/tenant/actor/scope headers, applies an explicit
  method/path allowlist, origin/CSRF checks for mutations, never logs tokens/bodies and forwards the
  session JWT. It is transport, not a permission proxy.
- No bearer token is embedded in source, `NEXT_PUBLIC_*`, URL/query/hash, localStorage,
  sessionStorage, logs, analytics, error pages or service-worker caches.
- UI text uses UTF-8 without mojibake. Customer names, Case references, filenames or precise
  quasi-identifiers do not enter notification text, browser document titles or URLs.
- Accessibility target is WCAG 2.2 AA for implemented screens: keyboard operation, visible focus,
  semantic landmarks/headings, labels/descriptions, error association, focus restoration, contrast,
  reduced motion, live-region restraint and non-colour status meaning.
- Responsive behavior preserves all security/status information. On smaller screens the three
  panes become labelled tabs/drawers; content is not silently dropped or mixed.
- Loading, empty, partial, stale, forbidden, not-found, conflict, locked, gone, degraded and
  retryable-failure states are distinct. Errors show safe reason codes and next actions, not raw
  stack traces or response bodies.
- Exact frontend dependency versions are resolved once with lockfile changes, compatibility checks
  and license/security review; no floating versions or `latest` tags are committed.
- Plan 08 runs only against synthetic or governance-approved development data. Future production
  identity, hosting, session topology and rollout remain a separate approved deployment design.

---

## Core Frontend Contracts

Create in `apps/web/src/types/workspace.ts`, `apps/web/src/types/session.ts` and
`apps/web/src/types/sse.ts`:

```typescript
export type HumanRole =
  | "case_handler"
  | "compliance_reviewer"
  | "knowledge_manager"
  | "system_administrator"
  | "audit_risk_reader";

export type Capability =
  | "case.list"
  | "case.read"
  | "conversation.turn.create"
  | "run.cancel"
  | "run.retry"
  | "evidence.read"
  | "evidence.review"
  | "draft.read"
  | "draft.edit"
  | "draft.submit"
  | "draft.approve"
  | "draft.export"
  | "policy.manage"
  | "policy.review"
  | "experience.privacy.review"
  | "experience.knowledge.publish"
  | "experience.suspend"
  | "experience.withdraw"
  | "experience.feature.manage"
  | "experience.collection.activate"
  | "official_source.manage"
  | "configuration.manage"
  | "kill_switch.engage"
  | "audit.read";

export interface SessionView {
  userId: string;
  tenantId: string;
  displayName: string;
  roles: readonly HumanRole[];
  capabilities: readonly Capability[];
  environment: "local_development";
  expiresAt: string;
}

export type WorkspacePane = "case" | "conversation" | "draft_and_evidence";
export type RightRailView =
  | "draft"
  | "versions"
  | "diff"
  | "evidence"
  | "citations"
  | "findings"
  | "experience";
export type ExperienceUseMode = "auto" | "disabled";

export interface WorkspacePrecondition {
  code: string;
  severity: "info" | "warning" | "blocking";
  message: string;
  actionKind:
    | "none"
    | "open_attachment"
    | "open_review"
    | "refresh"
    | "contact_authorized_role";
  resourceId?: string;
}

export interface CaseWorkspaceBootstrap {
  caseId: string;
  caseVersion: number;
  conversationId: string;
  conversationVersion: number;
  activeTurnId: string | null;
  activeRunId: string | null;
  activeRunStatus: string | null;
  canStartTurn: boolean;
  canEditDraft: boolean;
  canSubmitDraft: boolean;
  canApproveDraft: boolean;
  canRequestExport: boolean;
  preconditions: readonly WorkspacePrecondition[];
  lastEventCursor: string | null;
}

export type RunEventType =
  | "run_queued"
  | "run_started"
  | "agent_step_started"
  | "agent_step_completed"
  | "draft_version_created"
  | "compliance_completed"
  | "human_review_required"
  | "run_cancelling"
  | "run_cancelled"
  | "run_failed"
  | "run_completed";

export interface RunEvent {
  eventId: string;
  runId: string;
  eventType: RunEventType;
  payload: Readonly<Record<string, string | number | boolean | null>>;
  createdAt: string;
}

export interface SseConnectionState {
  phase: "idle" | "connecting" | "live" | "reconnecting" | "offline" | "terminal";
  lastCursor: string | null;
  retryCount: number;
  lastErrorCode: string | null;
}
```

Generated OpenAPI response types remain the wire contract. The handwritten types above model only
frontend composition state and capability projections; they must not duplicate domain state
machines or invent approval/readiness results.

## Planned File Structure

```text
apps/web/src/
  app/
    api/session/
    api/backend/[...path]/
    auth/local/
    cases/[id]/workspace/
    reviews/
    knowledge/
    admin/
    audit/
  components/
    auth/
    layout/
    workspace/
    conversation/
    attachments/
    drafts/
    evidence/
    reviews/
    experience/
    knowledge/
    administration/
    audit/
    feedback/
    ui/
  hooks/
    use-run-events.ts
    use-workspace-bootstrap.ts
    use-capability.ts
  lib/
    api/generated.ts
    api/client.ts
    api/problem-details.ts
    api/query-keys.ts
    auth/session.ts
    sse/parser.ts
    sse/reducer.ts
  types/
    session.ts
    workspace.ts
    sse.ts
  test/
    fixtures/
    msw/
    render.tsx
```

## Task 1: Freeze the Web Migration Gaps, Route Inventory, and Role Projection

**Files:**
- Modify: `aus-finops-ai-copilot/apps/web/package.json`
- Modify: `aus-finops-ai-copilot/apps/web/package-lock.json`
- Create: `aus-finops-ai-copilot/apps/web/vitest.config.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/test/setup.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/test/render.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/test/msw/server.ts`
- Create: `aus-finops-ai-copilot/apps/web/docs/plan08-route-capability-matrix.md`
- Create: `aus-finops-ai-copilot/apps/web/src/types/session.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/types/workspace.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/types/sse.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/navigation.ts`
- Create: `aus-finops-ai-copilot/apps/api/app/schemas/session.py`
- Create: `aus-finops-ai-copilot/apps/api/app/routers/session.py`
- Modify: `aus-finops-ai-copilot/apps/api/app/main.py`
- Create: `aus-finops-ai-copilot/apps/api/tests/session/test_session_projection.py`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/navigation.test.ts`
- Create: `aus-finops-ai-copilot/tests/migration/test_legacy_web_gap.py`
- Create: `aus-finops-ai-copilot/docs/api/openapi-plan08.json`
- Create: `aus-finops-ai-copilot/docs/api/allowlists/plan08.json`

**Interfaces:**

```python
class SessionProjection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    user_id: UUID
    tenant_id: UUID
    display_name: str
    roles: tuple[HumanRole, ...]
    capabilities: tuple[str, ...]
    environment: Literal["local_development"]
    expires_at: datetime
```

```typescript
export interface NavigationItem {
  id: string;
  href: string;
  label: string;
  requiredAny: readonly Capability[];
  prohibitedForContentIsolation?: boolean;
}

export function visibleNavigation(
  session: SessionView,
  items: readonly NavigationItem[],
): readonly NavigationItem[];
```

- [ ] **Step 1: Install and pin the unit-test harness**

Install `vitest`, `jsdom`, Testing Library, `@testing-library/jest-dom` and `msw` using
`--save-dev --save-exact`; add `test:unit`, `test:unit:watch` and `type-check` scripts plus strict
setup that fails unhandled MSW requests.

- [ ] **Step 2: Write legacy-gap and exact route inventory tests**

Prove the current client hardcodes `dev-token`, places manual domain types in one large API file,
polls active runs, reads `state_snapshot`, renders LangSmith links, combines generic review actions,
shows a tenant-wide search box, mixes Admin/Audit, exposes an obsolete `historical_case` document
type and contains mojibake. Record every active route/query/mutation to remove or replace.

- [ ] **Step 3: Write Session projection authorization tests**

Resolve the response only from Plan 01 `AuthorizedActor`; ignore token role claims. Test five roles,
multi-role union, inactive membership, no permission, cross-tenant attempt and environment
restriction. Return capability identifiers only, never Case IDs, content scope lists, secrets,
grants for another tenant or an implied role rank.

- [ ] **Step 4: Write navigation tests**

Test each single role, multi-role union, no-role empty state, direct URL access fallback, no
duplicate items and no System Administrator Case/Review/Knowledge-content links. Hiding a link does
not turn a backend denial into success.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
python -m pytest apps/api/tests/session/test_session_projection.py tests/migration/test_legacy_web_gap.py -q
npm --prefix apps/web run test:unit -- src/lib/navigation.test.ts
```

Expected: FAIL because the session route, typed projection and migration assertions do not exist.

- [ ] **Step 6: Implement contracts, endpoint and matrix**

Document the exact route → required capability → allowed projection → forbidden fields matrix.
Keep all DTOs strict and readonly/frozen. The endpoint performs no Case/domain content query.

- [ ] **Step 7: Verify**

```powershell
python -m pytest apps/api/tests/session/test_session_projection.py tests/migration/test_legacy_web_gap.py -q
npm --prefix apps/web run test:unit -- src/lib/navigation.test.ts
python scripts/export_openapi.py --output docs/api/openapi-plan08.json
python scripts/check_openapi_breaking.py --baseline docs/api/openapi-plan07.json --candidate docs/api/openapi-plan08.json --allowlist docs/api/allowlists/plan08.json
python -m ruff check apps/api/app/schemas/session.py apps/api/app/routers/session.py
python -m mypy apps/api/app/schemas/session.py apps/api/app/routers/session.py
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/package.json aus-finops-ai-copilot/apps/web/package-lock.json aus-finops-ai-copilot/apps/web/vitest.config.ts aus-finops-ai-copilot/apps/web/src/test aus-finops-ai-copilot/apps/web/docs/plan08-route-capability-matrix.md aus-finops-ai-copilot/apps/web/src/types aus-finops-ai-copilot/apps/web/src/lib/navigation.ts aus-finops-ai-copilot/apps/web/src/lib/navigation.test.ts aus-finops-ai-copilot/apps/api/app/schemas/session.py aus-finops-ai-copilot/apps/api/app/routers/session.py aus-finops-ai-copilot/apps/api/app/main.py aus-finops-ai-copilot/apps/api/tests/session/test_session_projection.py aus-finops-ai-copilot/tests/migration/test_legacy_web_gap.py aus-finops-ai-copilot/docs/api/openapi-plan08.json aus-finops-ai-copilot/docs/api/allowlists/plan08.json
git commit -m "feat: define role-aware web projections"
```

## Task 2: Establish the Frontend Test Harness and Accessible UI Primitives

**Files:**
- Modify: `aus-finops-ai-copilot/apps/web/package.json`
- Modify: `aus-finops-ai-copilot/apps/web/package-lock.json`
- Create: `aus-finops-ai-copilot/apps/web/playwright.config.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/components/ui/button.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/ui/status-badge.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/ui/alert.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/ui/empty-state.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/ui/skeleton.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/ui/tabs.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/ui/sr-status.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/globals.css`
- Create: `aus-finops-ai-copilot/apps/web/src/components/ui/ui-primitives.test.tsx`

**Interfaces:**

```typescript
export interface ActionState {
  kind: "enabled" | "disabled" | "pending";
  reason?: string;
}

export function Button(props: {
  actionState?: ActionState;
  pendingLabel?: string;
  children: React.ReactNode;
} & React.ButtonHTMLAttributes<HTMLButtonElement>): React.JSX.Element;
```

- [ ] **Step 1: Add exact pinned test dependencies and scripts**

Install `@playwright/test`, `axe-core` and `@axe-core/playwright` with
`--save-dev --save-exact`; commit the resolved lockfile. Add `test:e2e`, `test:a11y` and an ESLint
9-compatible `lint` command to Task 1's unit/type-check scripts.

- [ ] **Step 2: Write primitive interaction/accessibility tests**

Test native disabled semantics, pending announcement without repeated live-region spam, focus ring,
keyboard tabs, status text plus icon (not colour alone), labelled skeleton, alert severity,
empty-state action and reduced-motion behavior.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
npm --prefix apps/web ci
npm --prefix apps/web run test:unit -- src/components/ui/ui-primitives.test.tsx
```

Expected: test command fails because the primitives are absent.

- [ ] **Step 4: Implement the primitives and token corrections**

Reuse existing Radix dependencies. Remove the CSS `@import` for Google Fonts because `next/font`
already supplies the fonts; fix UTF-8 comments/copy, disabled states, focus-visible styles,
high-contrast status tokens and `prefers-reduced-motion`.

- [ ] **Step 5: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/ui/ui-primitives.test.tsx
npm --prefix apps/web run lint
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/package.json aus-finops-ai-copilot/apps/web/package-lock.json aus-finops-ai-copilot/apps/web/playwright.config.ts aus-finops-ai-copilot/apps/web/src/components/ui aus-finops-ai-copilot/apps/web/src/app/globals.css
git commit -m "test: establish accessible web harness"
```

## Task 3: Generate the API Types and Split the Legacy Client by Domain

**Files:**
- Modify: `aus-finops-ai-copilot/apps/web/package.json`
- Modify: `aus-finops-ai-copilot/apps/web/package-lock.json`
- Create: `aus-finops-ai-copilot/apps/web/scripts/generate-api-types.mjs`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/generated.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/client.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/problem-details.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/query-keys.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/session-api.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/case-api.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/conversation-api.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/draft-api.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/evidence-api.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/review-api.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/policy-api.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/experience-api.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/admin-api.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/audit-api.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/api/client.test.ts`
- Modify: `aus-finops-ai-copilot/apps/web/src/components/providers/QueryProvider.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/lib/api.ts`

**Interfaces:**

```typescript
export interface ApiProblem {
  status: number;
  code: string;
  title: string;
  detail: string;
  retryable: boolean;
  correlationId?: string;
  currentVersion?: number;
}

export async function apiRequest<T>(
  path: string,
  init?: RequestInit,
): Promise<T>;
```

- [ ] **Step 1: Pin the OpenAPI generator and write determinism tests**

Install `openapi-typescript` exactly. Generate from `docs/api/openapi-plan08.json`; fail when the
artifact hash changes without regeneration, when forbidden generic retrieval appears, or when
generated output differs on a second run.

- [ ] **Step 2: Write API transport tests**

Test BFF-relative URLs only, credentials included, CSRF header on mutation, idempotency and
`If-Match` headers, abort/timeout, JSON/problem-details parsing, `410 Gone`, no body/token logging,
no retry of semantic `409/412/423`, and bounded retry only for approved safe reads.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
npm --prefix apps/web run generate:api
npm --prefix apps/web run test:unit -- src/lib/api/client.test.ts
```

Expected: FAIL because generated types and split client do not exist.

- [ ] **Step 4: Implement generated wire types and domain wrappers**

Delete handwritten domain wire interfaces after each caller migrates. Preserve `api.ts` only as a
deprecated compatibility re-export fence until Task 19 removes it; it must contain no endpoint,
token or polling implementation. Configure React Query with no persistent cache, no global mutation
retry and reason-aware safe-read retry only.

- [ ] **Step 5: Verify**

```powershell
npm --prefix apps/web run generate:api
git diff --exit-code -- apps/web/src/lib/api/generated.ts
npm --prefix apps/web run test:unit -- src/lib/api/client.test.ts
npm --prefix apps/web run type-check
```

Expected: all commands exit 0 and generated output is reproducible.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/package.json aus-finops-ai-copilot/apps/web/package-lock.json aus-finops-ai-copilot/apps/web/scripts/generate-api-types.mjs aus-finops-ai-copilot/apps/web/src/lib/api aus-finops-ai-copilot/apps/web/src/lib/api.ts aus-finops-ai-copilot/apps/web/src/components/providers/QueryProvider.tsx
git commit -m "feat: generate typed domain api client"
```

## Task 4: Add the Local-Only HttpOnly Session Bridge and Safe BFF

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/lib/auth/session.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/auth/path-allowlist.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/app/api/session/route.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/app/api/backend/[...path]/route.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/app/auth/local/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/auth/SessionProvider.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/auth/SessionBoundary.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/layout.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/.env.example`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/auth/session.test.ts`
- Create: `aus-finops-ai-copilot/apps/web/tests/auth-session.spec.ts`
- Create: `aus-finops-ai-copilot/tests/security/test_web_bff_boundaries.py`

**Interfaces:**

```typescript
export interface LocalSessionCommand {
  shortLivedJwt: string;
}

export async function createLocalSession(command: LocalSessionCommand): Promise<void>;
export async function clearLocalSession(): Promise<void>;
export async function loadSessionProjection(): Promise<SessionView>;
```

- [ ] **Step 1: Write startup and session-cookie tests**

The local session route exists only when `APP_ENV=local_development`, accepts an already-issued
short-lived Plan 01 JWT, calls the backend Session endpoint to cryptographically validate issuer,
audience, signature, expiry, active user/membership and tenant before storage, then sets an
HttpOnly, SameSite=Strict, path-scoped cookie and never returns/prints the token. Non-local startup
fails if the route is enabled. Sign-out clears it.

- [ ] **Step 2: Write BFF boundary and CSRF tests**

Allow only exact Plans 01–07 API method/path templates plus Task 1's Session route. Reject absolute URLs, dot segments,
encoded traversal, unsupported methods, generic retrieval, caller Authorization/tenant/actor/scope
headers and cross-origin mutation. Forward no `Set-Cookie` from upstream and never cache content.

- [ ] **Step 3: Write browser session tests**

Paste an ordinary seeded-user JWT in the local page, authenticate, refresh and recover the session,
expire it and sign out. The entry uses a password-style, autocomplete-disabled field that clears on
submission; afterward no token appears in rendered DOM, URL, local/session storage, console,
network response body or rendered error.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/lib/auth/session.test.ts
npm --prefix apps/web run test:e2e -- auth-session.spec.ts
python -m pytest tests/security/test_web_bff_boundaries.py -q
```

Expected: FAIL because the session bridge/BFF does not exist.

- [ ] **Step 5: Implement the development transport**

The bridge does not mint or refresh JWTs; users obtain ordinary tokens from Plan 01's local script.
The BFF attaches the cookie token server-side, adds CSRF/idempotency headers, streams allowed SSE/
On sign-out, expiry, tenant/user change or failed session validation, cancel active requests and
clear the entire in-memory React Query cache before rendering another persona.

- [ ] **Step 6: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/lib/auth/session.test.ts
npm --prefix apps/web run test:e2e -- auth-session.spec.ts
python -m pytest tests/security/test_web_bff_boundaries.py -q
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/lib/auth aus-finops-ai-copilot/apps/web/src/app/api aus-finops-ai-copilot/apps/web/src/app/auth aus-finops-ai-copilot/apps/web/src/components/auth aus-finops-ai-copilot/apps/web/src/app/layout.tsx aus-finops-ai-copilot/apps/web/.env.example aus-finops-ai-copilot/apps/web/tests/auth-session.spec.ts aus-finops-ai-copilot/tests/security/test_web_bff_boundaries.py
git commit -m "feat: secure local browser sessions"
```

## Task 5: Implement Cursor-Resumable SSE and Authoritative Cache Reconciliation

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/lib/sse/parser.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/sse/reducer.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/hooks/use-run-events.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/components/feedback/ConnectionStatus.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/sse/parser.test.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/sse/reducer.test.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/hooks/use-run-events.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/sse-reconnect.spec.ts`

**Interfaces:**

```typescript
export interface UseRunEventsOptions {
  runId: string | null;
  initialCursor: string | null;
  enabled: boolean;
  onTerminal: (event: RunEvent) => Promise<void>;
}

export interface UseRunEventsResult {
  events: readonly RunEvent[];
  connection: SseConnectionState;
  reconnectNow: () => void;
}

export function useRunEvents(options: UseRunEventsOptions): UseRunEventsResult;
```

- [ ] **Step 1: Write incremental SSE parser tests**

Cover CRLF/LF, split UTF-8 chunks, multi-line `data`, event IDs, comments/heartbeat frames, safe
unknown event rejection, maximum event size, invalid JSON, duplicate IDs and no hidden/raw payload
keys. The parser emits only strict `RunEvent`.

- [ ] **Step 2: Write reducer/idempotency tests**

Order by persisted event cursor, ignore duplicates, reject backward/mismatched Run events, append
business summaries, update connection state and mark terminal only on a terminal event. Never infer
domain completion from connection close.

- [ ] **Step 3: Write reconnect/cache tests**

Connect through the BFF with `after=<lastCursor>`, simulate disconnect, bounded exponential retry
with jitter and offline detection, backfill missed events, then refetch Run, Conversation,
workspace-bootstrap, Draft and review queries. Test refresh from server cursor and no 5-second
polling fallback.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/lib/sse src/hooks/use-run-events.test.tsx
npm --prefix apps/web run test:e2e -- sse-reconnect.spec.ts
```

Expected: FAIL because the SSE parser/hook does not exist.

- [ ] **Step 5: Implement streaming, retry and reconciliation**

Use `fetch`/ReadableStream so the BFF session is included. Abort on component/run change, cap the
rendered in-memory event window while retaining the last cursor, and expose an explicit reconnect
action. Do not store business event bodies in browser persistent storage.

- [ ] **Step 6: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/lib/sse src/hooks/use-run-events.test.tsx
npm --prefix apps/web run test:e2e -- sse-reconnect.spec.ts
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/lib/sse aus-finops-ai-copilot/apps/web/src/hooks/use-run-events.ts aus-finops-ai-copilot/apps/web/src/hooks/use-run-events.test.tsx aus-finops-ai-copilot/apps/web/src/components/feedback/ConnectionStatus.tsx aus-finops-ai-copilot/apps/web/tests/sse-reconnect.spec.ts
git commit -m "feat: resume run events by durable cursor"
```

## Task 6: Build the Capability-Aware Application Shell

**Files:**
- Modify: `aus-finops-ai-copilot/apps/web/src/components/layout/Sidebar.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/components/layout/TopBar.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/layout/MobileNavigation.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/layout/EnvironmentBanner.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/layout/CapabilityRouteBoundary.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/layout/AppShell.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/layout.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/layout/app-shell.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/role-navigation.spec.ts`
- Create: `aus-finops-ai-copilot/tests/security/test_web_role_request_matrix.py`

**Interfaces:**

```typescript
export function useCapability(capability: Capability): boolean;

export function CapabilityRouteBoundary(props: {
  requiredAny: readonly Capability[];
  children: React.ReactNode;
}): React.JSX.Element;
```

- [ ] **Step 1: Write role and multi-role shell tests**

Verify navigation union for all five roles and multi-role users, explicit environment/session
identity, expiration/sign-out, keyboard/mobile navigation and current-route focus. No role rank or
single “admin” label is allowed.

- [ ] **Step 2: Write no-unauthorized-request tests**

Mount each route with MSW and assert System Administrator makes zero Case/Evidence/Draft/content
requests; Knowledge Manager makes zero source-Case/privacy-support requests; Case Handler makes no
review/admin/audit list request; Audit role makes no mutation. Direct URLs render a safe forbidden
state without firing the protected query.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/layout/app-shell.test.tsx
npm --prefix apps/web run test:e2e -- role-navigation.spec.ts
python -m pytest tests/security/test_web_role_request_matrix.py -q
```

Expected: FAIL because the legacy shell is static and identifies everyone as Admin.

- [ ] **Step 4: Implement the capability shell**

Remove the global Case/document search field because it has no governed scope contract. Render a
development banner, real Session projection, capability navigation and safe page landmarks.
`CapabilityRouteBoundary` is a request-prevention/UX component, never a backend authorization
substitute.

- [ ] **Step 5: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/layout/app-shell.test.tsx
npm --prefix apps/web run test:e2e -- role-navigation.spec.ts
python -m pytest tests/security/test_web_role_request_matrix.py -q
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/components/layout aus-finops-ai-copilot/apps/web/src/app/layout.tsx aus-finops-ai-copilot/apps/web/tests/role-navigation.spec.ts aus-finops-ai-copilot/tests/security/test_web_role_request_matrix.py
git commit -m "feat: add capability-aware application shell"
```

## Task 7: Replace the Case Detail Page with the Three-Pane Workspace Shell

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/app/cases/[id]/workspace/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/workspace/AgentWorkspace.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/workspace/WorkspaceHeader.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/workspace/WorkspacePaneTabs.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/workspace/WorkspaceErrorBoundary.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/hooks/use-workspace-bootstrap.ts`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/cases/[id]/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/workspace/agent-workspace.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/workspace-responsive.spec.ts`

**Interfaces:**

```typescript
export function useWorkspaceBootstrap(
  caseId: string,
): UseQueryResult<CaseWorkspaceBootstrap, ApiProblem>;

export function AgentWorkspace(props: {
  bootstrap: CaseWorkspaceBootstrap;
  left: React.ReactNode;
  center: React.ReactNode;
  right: React.ReactNode;
}): React.JSX.Element;
```

- [ ] **Step 1: Write bootstrap/state tests**

Require an authorized backend bootstrap projection; distinguish loading, forbidden/not-found
without enumeration, stale/conflict, partial/degraded and ready. Do not derive active Turn,
permissions or readiness from old `current_run_id`/snapshot fields.

- [ ] **Step 2: Write responsive/accessibility tests**

Desktop uses Case/Conversation/Draft-and-Evidence landmarks with independently scrollable panes.
Tablet/mobile uses labelled tabs/drawers preserving active-run banner, blocking reasons and action
status. Test keyboard order, focus restoration, landmarks, headings and 200% zoom.

- [ ] **Step 3: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/workspace/agent-workspace.test.tsx
npm --prefix apps/web run test:e2e -- workspace-responsive.spec.ts
```

Expected: FAIL because the workspace shell/bootstrap hook does not exist.

- [ ] **Step 4: Implement shell and compatibility redirect**

Make `/cases/{id}` redirect to `/cases/{id}/workspace` after authorization-safe routing. Remove the
legacy giant component rather than nesting it. Never include customer/Case identifiers in
`document.title` beyond a safe generic label.

- [ ] **Step 5: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/workspace/agent-workspace.test.tsx
npm --prefix apps/web run test:e2e -- workspace-responsive.spec.ts
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add "aus-finops-ai-copilot/apps/web/src/app/cases/[id]" aus-finops-ai-copilot/apps/web/src/components/workspace aus-finops-ai-copilot/apps/web/src/hooks/use-workspace-bootstrap.ts aus-finops-ai-copilot/apps/web/tests/workspace-responsive.spec.ts
git commit -m "feat: add three-pane agent workspace"
```

## Task 8: Build the Case, Attachment, Fact, and Readiness Pane

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/components/workspace/CasePane.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/workspace/CaseMetadataForm.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/attachments/CaseAttachmentUpload.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/attachments/AttachmentList.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/attachments/AttachmentStatus.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/evidence/FactStatusList.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/workspace/WorkflowPreconditions.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/attachments/attachment-list.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/workspace/workflow-preconditions.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/attachment-readiness.spec.ts`

**Interfaces:**

```typescript
export interface AttachmentProjection {
  attachmentId: string;
  displayName: string;
  status:
    | "uploaded"
    | "scanning"
    | "sanitizing"
    | "ocr"
    | "parsing"
    | "indexing"
    | "reconciling"
    | "ready"
    | "ready_with_warning"
    | "failed"
    | "quarantined";
  pageCount: number | null;
  warningCodes: readonly string[];
  safeAction: WorkspacePrecondition["actionKind"];
}
```

- [ ] **Step 1: Write attachment limit/status tests**

Render backend projections for maximum 10 files, 20 MB each, 100 MB total and 300 pages total
without recalculating authoritative eligibility. Test every processing state, low-confidence OCR
warning, failed/quarantined blocking, safe filename display and no raw object key/presigned URL.
The upload control performs early UX checks but submits through the governed Case attachment API;
backend limits remain authoritative. Active Turn locks upload/remove/reparse actions for every
viewer while preserving read and authenticated application-streamed download access.

- [ ] **Step 2: Write fact and precondition tests**

Show confirmed/unconfirmed/disputed/superseded fact status, provenance references and current
workflow progress without allowing direct Evidence mutation. Blocking conditions display exact safe
reason and governed action; no “run anyway”. Authorized Case-field edits include expected Case
version and are locked during an active Turn; a stale edit refetches rather than overwriting.

- [ ] **Step 3: Write readiness E2E**

With one attachment processing/failed/quarantined, execution remains disabled before and after
refresh and direct API attempt is rejected. After all become ready/reconciled, refetch bootstrap
enables execution. `ready_with_warning` remains visible and does not hide the page-level OCR risk.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/attachments/attachment-list.test.tsx src/components/workspace/workflow-preconditions.test.tsx
npm --prefix apps/web run test:e2e -- attachment-readiness.spec.ts
```

Expected: FAIL because the Case pane and readiness components do not exist.

- [ ] **Step 5: Implement projection-only Case pane**

Use the Plan 03 attachment/upload/readiness and Evidence APIs. Keep original complaint/source
content behind current Case authorization and never label AI classification as an approved fact.

- [ ] **Step 6: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/attachments/attachment-list.test.tsx src/components/workspace/workflow-preconditions.test.tsx
npm --prefix apps/web run test:e2e -- attachment-readiness.spec.ts
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/components/attachments aus-finops-ai-copilot/apps/web/src/components/evidence/FactStatusList.tsx aus-finops-ai-copilot/apps/web/src/components/workspace/CasePane.tsx aus-finops-ai-copilot/apps/web/src/components/workspace/CaseMetadataForm.tsx aus-finops-ai-copilot/apps/web/src/components/workspace/WorkflowPreconditions.tsx aus-finops-ai-copilot/apps/web/tests/attachment-readiness.spec.ts
git commit -m "feat: render case readiness and fact status"
```

## Task 9: Build Conversation, Turn Lock, Run Timeline, Cancel, and Retry

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/components/conversation/ConversationPane.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/conversation/MessageTimeline.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/conversation/RunEventTimeline.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/conversation/TurnComposer.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/conversation/RunActions.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/conversation/ExperienceUseModeField.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/conversation/turn-composer.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/conversation/run-actions.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/conversation-lock.spec.ts`
- Create: `aus-finops-ai-copilot/apps/web/tests/run-cancel-retry.spec.ts`

**Interfaces:**

```typescript
export interface SubmitTurnCommand {
  message: string;
  experienceUseMode: ExperienceUseMode;
  expectedConversationVersion: number;
  idempotencyKey: string;
}

export function TurnComposer(props: {
  bootstrap: CaseWorkspaceBootstrap;
  onSubmit: (command: SubmitTurnCommand) => Promise<void>;
}): React.JSX.Element;
```

- [ ] **Step 1: Write Conversation and message tests**

Render one long Case Conversation, distinguish human input, final Agent response, mixed-intent
sections and business Run events. The public Run timeline uses the six stable stage labels
`Supervisor Agent`, `Case Facts Agent`, `Policy Agent`, `Case Q&A Agent`, `Draft Agent` and
`Compliance Agent`; it may show reason-coded stage status and timestamps, but not tool internals,
hidden reasoning, raw context, LangSmith trace or uncommitted node output.

- [ ] **Step 2: Write input-lock and concurrency tests**

On submit, disable textarea/send synchronously, generate one idempotency key, send expected
Conversation version and never queue another message. Simulate two viewers: losing `409/423`
reconciles to the active Turn instead of retrying or keeping a phantom optimistic message.

- [ ] **Step 3: Write experience-mode tests**

Case Handler may choose `auto` or `disabled` per Turn. Persist selection in the request, reset from
authoritative Turn state, explain feature/Kill-Switch override and prevent model/event content from
changing it.

- [ ] **Step 4: Write cancel/retry tests**

Cancel once, render `cancelling` until terminal, keep input locked and preserve committed results.
Retry only a retryable terminal Run, require confirmation, use exact Turn/Run/version/idempotency
fields and show the new Run linked to the old one. Refresh/duplicate clicks cannot create extras.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/conversation/turn-composer.test.tsx src/components/conversation/run-actions.test.tsx
npm --prefix apps/web run test:e2e -- conversation-lock.spec.ts run-cancel-retry.spec.ts
```

Expected: FAIL because the Conversation pane and actions do not exist.

- [ ] **Step 6: Implement Conversation and Run controls**

Integrate Task 5 SSE and authoritative refetch. Use backend reason codes for resource limits,
awaiting-human, failed, cancelled and degraded experience. Map typed backend stage events to the
six public Agent labels without inferring stages from free text. Network/SSE failure never unlocks
input unless the authoritative bootstrap reports no active Turn.

- [ ] **Step 7: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/conversation/turn-composer.test.tsx src/components/conversation/run-actions.test.tsx
npm --prefix apps/web run test:e2e -- conversation-lock.spec.ts run-cancel-retry.spec.ts
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/components/conversation aus-finops-ai-copilot/apps/web/tests/conversation-lock.spec.ts aus-finops-ai-copilot/apps/web/tests/run-cancel-retry.spec.ts
git commit -m "feat: add locked conversation run controls"
```

## Task 10: Build Immutable Draft Versions, Section Status, and Deterministic Diff

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/DraftPanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/DraftVersionList.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/DraftSection.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/DraftDiff.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/DraftStatusBanner.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/draft-versions.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/draft-diff.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/draft-version-history.spec.ts`

**Interfaces:**

```typescript
export interface SelectedDraft {
  draftVersionId: string;
  versionNumber: number;
  contentHash: string;
  basisSnapshotId: string;
  status: string;
  origin: "agent_generated" | "human_edited" | "agent_repaired";
}

export interface DraftSelectionState {
  current: SelectedDraft | null;
  compareBaseId: string | null;
  view: "content" | "diff";
}
```

- [ ] **Step 1: Write immutable-version selection tests**

List version number/origin/status/time/actor-safe label, select old versions without changing the
active pointer, preserve selection through refetch where valid and mark superseded/approval-
invalidated versions. Never read a mutable Draft from a Run snapshot.

- [ ] **Step 2: Write section and status tests**

Render all complete Draft sections, unsupported-claim markers, Citation/Compliance evaluation
status and stale-dependency warnings. Failed Compliance may display the unverified version, but
copy/download/export controls are absent.

- [ ] **Step 3: Write deterministic Diff tests**

Request exact base/target IDs, show inserted/deleted/changed sections and unchanged sections
without recomputing semantic diffs in the browser. Test stale/deleted base, keyboard navigation,
screen-reader labels and no HTML injection from Draft text.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/drafts/draft-versions.test.tsx src/components/drafts/draft-diff.test.tsx
npm --prefix apps/web run test:e2e -- draft-version-history.spec.ts
```

Expected: FAIL because immutable Draft components do not exist.

- [ ] **Step 5: Implement the Draft read surfaces**

Render Draft text as text, never `dangerouslySetInnerHTML`. Reconcile selection with versioned REST
data and Task 5 events. Current status comes from Plan 06 projection, not client assumptions.

- [ ] **Step 6: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/drafts/draft-versions.test.tsx src/components/drafts/draft-diff.test.tsx
npm --prefix apps/web run test:e2e -- draft-version-history.spec.ts
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/components/drafts aus-finops-ai-copilot/apps/web/tests/draft-version-history.spec.ts
git commit -m "feat: render immutable draft versions"
```

## Task 11: Build Evidence, Citation, Finding, and Historical Experience Reference Views

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/components/evidence/EvidencePanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/evidence/EvidenceItem.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/evidence/EvidenceRelations.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/evidence/CitationPanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/evidence/ComplianceFindingPanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/experience/ExperienceReferencePanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/evidence/evidence-panel.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/evidence/citation-finding.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/experience/experience-reference.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/draft-basis-panels.spec.ts`

**Interfaces:**

```typescript
export type EvidenceStatus =
  | "proposed"
  | "verified"
  | "disputed"
  | "rejected"
  | "superseded"
  | "withdrawn";

export interface ExperienceReferenceProjection {
  versionId: string;
  usageId: string;
  relevanceBand: string;
  similaritySummary: string;
  materialDifferenceSummary: string;
  applicabilityLimits: readonly string[];
  adopted: boolean;
}
```

- [ ] **Step 1: Write Evidence/provenance tests**

Render source type, fact type, verification/materiality/page-level OCR quality, provenance locator and
relations. Conflicting items coexist as disputed; UI never merges/overwrites them or provides a
Case Handler verification mutation.

- [ ] **Step 2: Write Citation and Finding tests**

Map every Draft claim to exact Citation support type/source/version/locator. Display unsupported,
partial and stale citations plus Finding severity, deterministic floor, reviewability, reason and
resolution. Critical/hard/non-reviewable Finding has no override control.

- [ ] **Step 3: Write historical experience isolation tests**

Render current Turn/Run used sanitized summaries only under
`NON_AUTHORITATIVE_TENANT_EXPERIENCE`, with similarities, material differences and applicability
limits. It has no copy-to-Draft, add-to-Evidence, Citation, policy or tenant-wide-search control and
never reveals another Case/customer identifier.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/evidence/evidence-panel.test.tsx src/components/evidence/citation-finding.test.tsx src/components/experience/experience-reference.test.tsx
npm --prefix apps/web run test:e2e -- draft-basis-panels.spec.ts
```

Expected: FAIL because the basis/reference panels do not exist.

- [ ] **Step 5: Implement read-only right-rail panels**

Fetch each projection only when its labelled tab is opened and the session has the required
capability; disable automatic prefetch that could request unauthorized content. All source text is
untrusted and rendered as inert text.

- [ ] **Step 6: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/evidence/evidence-panel.test.tsx src/components/evidence/citation-finding.test.tsx src/components/experience/experience-reference.test.tsx
npm --prefix apps/web run test:e2e -- draft-basis-panels.spec.ts
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/components/evidence aus-finops-ai-copilot/apps/web/src/components/experience/ExperienceReferencePanel.tsx aus-finops-ai-copilot/apps/web/src/components/experience/experience-reference.test.tsx aus-finops-ai-copilot/apps/web/tests/draft-basis-panels.spec.ts
git commit -m "feat: render governed draft basis panels"
```

## Task 12: Add Case Handler Draft Editing and Submission Without In-Place Mutation

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/DraftEditor.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/DraftSubmission.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/UnsavedChangesGuard.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/draft-editor.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/draft-submission.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/draft-edit-submit.spec.ts`
- Create: `aus-finops-ai-copilot/tests/security/test_web_draft_mutation_boundaries.py`

**Interfaces:**

```typescript
export interface CreateManualDraftVersionCommand {
  parentDraftVersionId: string;
  parentContentHash: string;
  expectedCaseVersion: number;
  expectedConversationVersion: number;
  sections: Readonly<Record<string, string>>;
  idempotencyKey: string;
}
```

- [ ] **Step 1: Write edit-lock and version tests**

Only an authorized Case Handler can open the editor; active Turn locks editing. Save creates a new
`human_edited` version using exact parent/hash/CAS/idempotency data. Original/old versions remain
unchanged. Conflict refetches and offers a non-destructive comparison, never blind overwrite.

- [ ] **Step 2: Write full-recheck tests**

After save, display `citation_check_pending/compliance_check_pending`; no submit/approve/export is
available until the complete new-version checks finish. Unsupported user claims remain saved but
visibly block later gates.

- [ ] **Step 3: Write submission/separation tests**

Submit the exact current hash for independent review. The submitting Handler cannot approve their
own Draft, and the UI does not expose “approve with edits”. Multiple-role same-person still sees
the separation blocker returned by the backend.

- [ ] **Step 4: Write safe form tests**

Validate exact section schema/length, preserve plain text, block hidden HTML execution, associate
errors, prompt on unsaved navigation and avoid placing Draft text in logs/analytics/URLs.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/drafts/draft-editor.test.tsx src/components/drafts/draft-submission.test.tsx
npm --prefix apps/web run test:e2e -- draft-edit-submit.spec.ts
python -m pytest tests/security/test_web_draft_mutation_boundaries.py -q
```

Expected: FAIL because the governed editor/submission flow does not exist.

- [ ] **Step 6: Implement new-version edit and submit flows**

Use Plan 06 manual-edit/submit APIs and problem details. Invalidate/refetch Draft, Diff, Citation,
Finding, approval and export queries after each committed response; do not fabricate successful
state optimistically.

- [ ] **Step 7: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/drafts/draft-editor.test.tsx src/components/drafts/draft-submission.test.tsx
npm --prefix apps/web run test:e2e -- draft-edit-submit.spec.ts
python -m pytest tests/security/test_web_draft_mutation_boundaries.py -q
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/components/drafts aus-finops-ai-copilot/apps/web/tests/draft-edit-submit.spec.ts aus-finops-ai-copilot/tests/security/test_web_draft_mutation_boundaries.py
git commit -m "feat: add immutable draft editing flow"
```

## Task 13: Build the Compliance Reviewer Workbench and Exact Draft Approval/Export Flow

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/app/reviews/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/reviews/[reviewId]/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/reviews/ReviewQueue.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/reviews/ReviewPackage.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/reviews/FindingResolutionForm.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/reviews/DraftApprovalForm.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/CopyApprovedDraftButton.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/ExportPanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/reviews/reviewer-workbench.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/drafts/export-panel.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/draft-review-export.spec.ts`
- Create: `aus-finops-ai-copilot/tests/security/test_web_approval_export_gates.py`

**Interfaces:**

```typescript
export interface DraftApprovalCommand {
  draftVersionId: string;
  contentHash: string;
  complianceEvaluationId: string;
  expectedReviewVersion: number;
  decision: "approve" | "reject";
  reasonCode: string;
  supportArtifactId?: string;
  idempotencyKey: string;
}

export interface ExportCommand {
  draftVersionId: string;
  contentHash: string;
  format: "docx" | "pdf";
  idempotencyKey: string;
}
```

- [ ] **Step 1: Write assigned queue/projection tests**

Only assigned and authorized Review packages load. Queue distinguishes Draft, Evidence/Finding,
internal policy and changed official snapshot review kinds; opening one fetches only its typed
package. A Draft package shows only the current Run's actually used experience references and
history-fact/old-policy/identity/single-example/over-consistency pollution checks; Reviewer has no
experience search control. Case Handler/KM/Admin denial makes zero package-content request.

- [ ] **Step 2: Write Finding resolution tests**

Only reviewable Findings show a structured resolution form with reason/support. Critical, hard
boundary, policy gap and unresolved regulatory conflict remain non-reviewable. Resolution uses
exact Finding/version/CAS and cannot edit Draft/Evidence in place.

Assigned reviewable Evidence/OCR/Human Attestation decisions use their exact Evidence/version and
Evidence Service proposal endpoint with reason/support; conflicting Evidence remains coexisting.
Legal Hold controls appear only under the separately granted high-sensitive permission, and issue/
release separation follows the backend rule.

- [ ] **Step 3: Write exact approval tests**

Approve/reject the exact Draft/hash/evaluation after verifying current Citation/Compliance,
dependencies and reviewer separation. Stale content, withdrawn dependency, experience
invalidation, active edit/recheck, same submitter or duplicate action is reconciled from backend.
There is no approval-with-edits action.

For internal policy and changed official snapshots, approve/reject the exact immutable version/diff
as a different natural person from the uploader where required. Display `approval_status` separately
from `activation_status`; approval success never claims the version is searchable before Milvus
Strong readback/reconciliation and atomic activation.

- [ ] **Step 4: Write copy/download/export gates**

Before valid approval, no copy/download/export controls and keyboard/context-menu copy affordances
are suppressed as UX friction; direct BFF/API attempts still return denial. After approval, request
copy content only through the audited Plan 06 copy endpoint, or request DOCX/PDF and stream the
authenticated exact artifact. Verify safe server filename/content type and never expose an object
store URL; revoke the short-lived browser blob URL immediately after the user-initiated download.
No send-to-customer control exists.

- [ ] **Step 5: Write asynchronous export tests**

Render queued/rendering/ready/failed/expired/invalidated status from the export job, resume via
events/refetch, prevent duplicate requests with idempotency, and recheck gate on download. Draft or
dependency change invalidates old ready artifacts.

- [ ] **Step 6: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/reviews/reviewer-workbench.test.tsx src/components/drafts/export-panel.test.tsx
npm --prefix apps/web run test:e2e -- draft-review-export.spec.ts
python -m pytest tests/security/test_web_approval_export_gates.py -q
```

Expected: FAIL because the typed Reviewer workbench/export flow does not exist.

- [ ] **Step 7: Implement Reviewer actions and authenticated export**

Use Plan 06 review/approval/export APIs plus Plan 03/04 typed review packages. Every mutation
includes exact object/version/hash, idempotency and reason/support fields. Backend denial always
overrides local capability visibility.

- [ ] **Step 8: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/reviews/reviewer-workbench.test.tsx src/components/drafts/export-panel.test.tsx
npm --prefix apps/web run test:e2e -- draft-review-export.spec.ts
python -m pytest tests/security/test_web_approval_export_gates.py -q
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 9: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/app/reviews aus-finops-ai-copilot/apps/web/src/components/reviews aus-finops-ai-copilot/apps/web/src/components/drafts/CopyApprovedDraftButton.tsx aus-finops-ai-copilot/apps/web/src/components/drafts/ExportPanel.tsx aus-finops-ai-copilot/apps/web/src/components/drafts/export-panel.test.tsx aus-finops-ai-copilot/apps/web/tests/draft-review-export.spec.ts aus-finops-ai-copilot/tests/security/test_web_approval_export_gates.py
git commit -m "feat: add exact review approval and export ui"
```

## Task 14: Build the Source-Aware Historical Experience Privacy Review UI

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/app/reviews/experience-privacy/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/reviews/experience-privacy/[versionId]/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/experience/PrivacyReviewQueue.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/experience/PrivacyComparison.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/experience/PrivacyAssessmentPanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/experience/PrivacyDecisionForm.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/experience/privacy-review.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/experience-privacy-review.spec.ts`
- Create: `aus-finops-ai-copilot/tests/security/test_web_experience_privacy_projection.py`

**Interfaces:**

```typescript
export interface PrivacyDecisionCommand {
  versionId: string;
  contentHash: string;
  privacyAssessmentId: string;
  decision: "approve" | "reject" | "request_correction";
  reasonCode: string;
  expectedVersion: number;
  idempotencyKey: string;
}
```

- [ ] **Step 1: Write assigned-source access tests**

Only an assigned Compliance Reviewer with current source-Case access opens the package. The route
audits source comparison. KM/Admin/Handler/unrelated Reviewer makes zero source request. A
not-found response does not reveal whether another tenant/source exists.

- [ ] **Step 2: Write controlled comparison tests**

Show original authorized projection and immutable sanitized candidate side by side with explicit
field labels, transformation categories/counts, residual scan, semantic-fidelity and
re-identification conclusions. Never expose temporary pseudonym mapping, detected raw-value list,
hidden reasoning, object keys or direct source downloads.

- [ ] **Step 3: Write hard-block and deletion-proof tests**

No decision form appears until pseudonym deletion proof is present. High/Critical risk,
Critical leakage, failed residual/fidelity check, stale source/hash or invalidated Draft is
non-reviewable and visibly excluded; humans cannot override it.

- [ ] **Step 4: Write consolidated-decision tests**

One decision covers the immutable candidate version, not each detected entity. Approve advances
only to knowledge review; reject is terminal for that version; correction creates a new version/
processing cycle rather than editing the candidate. Duplicate/stale decisions reconcile safely.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/experience/privacy-review.test.tsx
npm --prefix apps/web run test:e2e -- experience-privacy-review.spec.ts
python -m pytest tests/security/test_web_experience_privacy_projection.py -q
```

Expected: FAIL because privacy review UI does not exist.

- [ ] **Step 6: Implement privacy review views**

Use Plan 07 privacy queue/package/decision endpoints. Do not retain source comparison in persistent
browser cache after route exit; remove queries and clear component state on unmount/session change.

- [ ] **Step 7: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/experience/privacy-review.test.tsx
npm --prefix apps/web run test:e2e -- experience-privacy-review.spec.ts
python -m pytest tests/security/test_web_experience_privacy_projection.py -q
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/app/reviews/experience-privacy aus-finops-ai-copilot/apps/web/src/components/experience aus-finops-ai-copilot/apps/web/tests/experience-privacy-review.spec.ts aus-finops-ai-copilot/tests/security/test_web_experience_privacy_projection.py
git commit -m "feat: add governed experience privacy review ui"
```

## Task 15: Build the Sanitized-Only Knowledge Manager Workspace

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/app/knowledge/layout.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/knowledge/policies/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/knowledge/experience-review/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/knowledge/experience-review/[versionId]/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/knowledge/collections/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/knowledge/PolicyVersionWorkspace.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/knowledge/ExperienceKnowledgeReview.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/knowledge/CollectionActivationPanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/knowledge/knowledge-workspace.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/knowledge-workspace.spec.ts`
- Create: `aus-finops-ai-copilot/tests/security/test_web_knowledge_projection.py`

**Interfaces:**

```typescript
export interface ExperiencePublishCommand {
  versionId: string;
  contentHash: string;
  privacyApprovalId: string;
  decision: "publish" | "reject" | "request_correction";
  reasonCode: string;
  expectedVersion: number;
  idempotencyKey: string;
}

export interface AliasApprovalCommand {
  activationId: string;
  expectedVersion: number;
  idempotencyKey: string;
}
```

- [ ] **Step 1: Write policy lifecycle workspace tests**

Show upload/reprocess, immutable source/version, approval versus activation status, file-safety/
index/reconciliation state and old-active-version continuity. Legacy policy/product/manual rows
remain quarantined with explicit reprocess action; no inherited approval or direct generic upload
path is used. The uploading Knowledge Manager cannot approve the same policy version; approval
remains a different Compliance Reviewer action in Task 13.

- [ ] **Step 2: Write sanitized-only experience tests**

KM sees only sanitized version, privacy conclusion, historical policy labels, applicability and
quality checks. Assert zero source Case/Evidence/original Draft/privacy-support request. The same
person who performed privacy review cannot publish even when multi-role.

- [ ] **Step 3: Write atomic publish-status tests**

Publish submits exact version/hash/privacy approval and then renders `indexing_pending`; it does not
claim published until Strong readback/reconciliation event and authoritative refetch say
`published`. Reject/correction do not edit in place. Suspend/withdraw is immediate; republish uses a
new version/full chain.

- [ ] **Step 4: Write Collection Alias four-eyes tests**

Show signed reconciliation/Gold/security/capacity gate reports, exact Alias/physical collection and
current generation. Two different authorized Knowledge Managers approve; same person, Service
Account, System Admin and Worker cannot. Failed hard gate has no approve button; technical execution
status is distinct from human approval.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/knowledge/knowledge-workspace.test.tsx
npm --prefix apps/web run test:e2e -- knowledge-workspace.spec.ts
python -m pytest tests/security/test_web_knowledge_projection.py -q
```

Expected: FAIL because the Knowledge Manager workspace does not exist.

- [ ] **Step 6: Implement policy, experience and Collection governance views**

Use Plan 04/07 APIs and capability-specific query hooks. Do not expose Collection switching to an
ordinary upload action or treat Milvus status as business approval.

- [ ] **Step 7: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/knowledge/knowledge-workspace.test.tsx
npm --prefix apps/web run test:e2e -- knowledge-workspace.spec.ts
python -m pytest tests/security/test_web_knowledge_projection.py -q
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/app/knowledge aus-finops-ai-copilot/apps/web/src/components/knowledge aus-finops-ai-copilot/apps/web/tests/knowledge-workspace.spec.ts aus-finops-ai-copilot/tests/security/test_web_knowledge_projection.py
git commit -m "feat: add sanitized knowledge governance workspace"
```

## Task 16: Build the Content-Blind System Administrator Workspace

**Files:**
- Modify: `aus-finops-ai-copilot/apps/web/src/app/admin/official-sources/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/admin/access/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/admin/configuration/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/admin/experience/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/admin/operations/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/administration/FourEyesProposal.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/administration/OfficialSourceAllowlist.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/administration/ExperienceFeatureControl.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/administration/KillSwitchPanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/administration/OperationsHealth.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/administration/admin-workspace.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/admin-content-isolation.spec.ts`
- Create: `aus-finops-ai-copilot/tests/security/test_web_admin_content_blindness.py`

**Interfaces:**

```typescript
export interface FourEyesProposalCommand {
  objectType: string;
  objectId: string;
  candidateConfigHash: string;
  expectedVersion: number;
  reasonCode: string;
  idempotencyKey: string;
}

export interface EmergencyStopCommand {
  scopeType: "global" | "tenant" | "feature" | "official_source";
  scopeId: string;
  expectedVersion: number;
  reasonCode: string;
  idempotencyKey: string;
}
```

- [ ] **Step 1: Write content-blind request tests**

Across every Admin route, capture network calls and prove no Case, customer, message, attachment,
Evidence, Draft, policy body, experience body, search text, vector or source-comparison endpoint is
requested. Health views use counts/status/config versions/reason codes only.

- [ ] **Step 2: Write official-source four-eyes tests**

Create/modify/re-enable exact HTTPS allowlist configs using two different natural-person System
Administrators. One authorized admin may immediately pause. Same person, Service Account and token
role claim fail; restore requires the full approved flow. Page never previews fetched policy body.

- [ ] **Step 3: Write experience-feature tests**

Feature default-off; show exact approved evaluation/config refs, privacy/KM assignments, quota,
delay/rescan/retention policy versions and independent Kill Switch. Two different admins enable;
missing/failed report blocks. Admin cannot publish experience or activate Collection Alias.

- [ ] **Step 4: Write user/permission and emergency-stop tests**

High-sensitive access/role changes use Plan 01 proposal/second approval. One authorized admin can
engage Kill Switch with reason; recovery requires the configured different-user confirmation and
health gates. Ordinary UI provides no bootstrap bypass.

- [ ] **Step 5: Write versioned runtime-configuration tests**

Show approved candidate/current versions and evaluation refs for model, Prompt, graph and
deterministic resource-budget configuration without displaying secrets or letting the browser
invent numeric values. Any high-sensitive activation/recovery uses the backend proposal/approval
flow; missing evaluation/UAT evidence stays inactive.

- [ ] **Step 6: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/administration/admin-workspace.test.tsx
npm --prefix apps/web run test:e2e -- admin-content-isolation.spec.ts
python -m pytest tests/security/test_web_admin_content_blindness.py -q
```

Expected: FAIL because the legacy Admin page mixes Audit/fake phase cards and lacks governed controls.

- [ ] **Step 7: Implement metadata-only administration**

Remove browser environment-variable checklists, pgvector/OpenAI-specific legacy text and fake phase
cards. Render only current API projections; secret values remain deployment-managed and never
editable/displayed.

- [ ] **Step 8: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/administration/admin-workspace.test.tsx
npm --prefix apps/web run test:e2e -- admin-content-isolation.spec.ts
python -m pytest tests/security/test_web_admin_content_blindness.py -q
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 9: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/app/admin aus-finops-ai-copilot/apps/web/src/components/administration aus-finops-ai-copilot/apps/web/tests/admin-content-isolation.spec.ts aus-finops-ai-copilot/tests/security/test_web_admin_content_blindness.py
git commit -m "feat: add content-blind administration workspace"
```

## Task 17: Build the Read-Only Audit and Risk Workspace

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/app/audit/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/audit/[objectType]/[objectId]/page.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/audit/AuditEventTable.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/audit/AuditObjectTimeline.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/audit/RunProvenancePanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/audit/ExportHistoryPanel.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/audit/audit-workspace.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/audit-readonly.spec.ts`
- Create: `aus-finops-ai-copilot/tests/security/test_web_audit_scope.py`

**Interfaces:**

```typescript
export interface AuditFilterState {
  objectType: string | null;
  action: string | null;
  actorId: string | null;
  from: string | null;
  to: string | null;
  pageCursor: string | null;
}
```

- [ ] **Step 1: Write granted-scope and field-projection tests**

Audit/Risk Reader sees only authorized tenant/resource/field projections. Unknown `viewer` does not
gain the role. Same-tenant unauthorized objects return non-enumerating not-found. Diagnostic
snapshot/body access requires a separate explicit grant and is not loaded by default.

- [ ] **Step 2: Write append-only timeline tests**

Render file processing, policy/version/activation, Turn/Run/node, tool type, Evidence, Draft,
Finding, approval/invalidation, export, experience, configuration and Kill Switch events using safe
metadata. Never display hidden reasoning, prompt/context, query text, search text, vectors, tokens,
keys or unnecessary PII.

- [ ] **Step 3: Write read-only tests**

No button/form/menu issues a business mutation. Filter/pagination uses allowlisted fields and
cursor, prevents formula/HTML injection on copied audit metadata, and does not offer physical
delete. Legal Hold is visible only where separately authorized.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/audit/audit-workspace.test.tsx
npm --prefix apps/web run test:e2e -- audit-readonly.spec.ts
python -m pytest tests/security/test_web_audit_scope.py -q
```

Expected: FAIL because Audit is currently mixed into the legacy Admin page.

- [ ] **Step 5: Implement the read-only Audit workspace**

Use the Plan 01 audit endpoints and typed redacted projections. Remove Audit requests from System
Administrator routes unless that natural person also has the explicit audit capability.

- [ ] **Step 6: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/audit/audit-workspace.test.tsx
npm --prefix apps/web run test:e2e -- audit-readonly.spec.ts
python -m pytest tests/security/test_web_audit_scope.py -q
npm --prefix apps/web run type-check
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/app/audit aus-finops-ai-copilot/apps/web/src/components/audit aus-finops-ai-copilot/apps/web/tests/audit-readonly.spec.ts aus-finops-ai-copilot/tests/security/test_web_audit_scope.py
git commit -m "feat: add scoped read-only audit workspace"
```

## Task 18: Standardize Safe Errors, Empty/Degraded States, Notifications, and Accessibility

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/src/components/feedback/ProblemState.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/feedback/DegradedState.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/feedback/MutationResult.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/feedback/SafeNotification.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/feedback/problem-state.test.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/privacy/safe-labels.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/lib/privacy/safe-labels.test.ts`
- Create: `aus-finops-ai-copilot/apps/web/src/app/error.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/app/not-found.tsx`
- Create: `aus-finops-ai-copilot/apps/web/tests/error-degraded-states.spec.ts`
- Create: `aus-finops-ai-copilot/apps/web/tests/accessibility.spec.ts`

**Interfaces:**

```typescript
export type ProblemViewKind =
  | "forbidden"
  | "not_found"
  | "conflict"
  | "stale"
  | "locked"
  | "gone"
  | "offline"
  | "degraded"
  | "retryable"
  | "fatal";

export function toProblemView(problem: ApiProblem): {
  kind: ProblemViewKind;
  safeMessage: string;
  action: "none" | "refresh" | "reconnect" | "return_to_list";
};
```

- [ ] **Step 1: Write exact problem-state tests**

Map `401/403/404/409/410/412/423/429/5xx`, offline and abort separately. Do not enumerate hidden
resources, dump upstream bodies/stacks or suggest retry for semantic conflicts. Correlation ID is
copyable only when safe.

- [ ] **Step 2: Write degraded/empty-state tests**

Distinguish no Conversation, no Draft yet, no appropriate experience, optional experience
unavailable, mandatory retrieval blocked, empty review queue, pending index, unavailable structured
provider and expired export. Never represent “not configured” or “degraded” as successful/empty.

- [ ] **Step 3: Write notification privacy tests**

Toasts/banners/browser title/URL contain no customer name, raw Case reference, filename, Draft
content, exact quasi-identifier or source text. Use safe object type/status/correlation labels and
avoid live-region flooding during SSE.

- [ ] **Step 4: Write WCAG browser tests**

Run axe on shell, workspace, Draft editor, Reviewer, privacy, Knowledge, Admin and Audit pages;
keyboard-test dialogs/tabs/forms, focus restoration, error summary, reduced motion, contrast,
non-colour status and mobile zoom.

- [ ] **Step 5: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/components/feedback/problem-state.test.tsx src/lib/privacy/safe-labels.test.ts
npm --prefix apps/web run test:e2e -- error-degraded-states.spec.ts
npm --prefix apps/web run test:a11y -- accessibility.spec.ts
```

Expected: FAIL because standardized safe states/accessibility coverage does not exist.

- [ ] **Step 6: Implement safe shared states**

Replace ad-hoc error strings and spinners page by page. Use focus-managed Radix dialogs and a
single polite status region per workflow area.

- [ ] **Step 7: Verify**

```powershell
npm --prefix apps/web run test:unit -- src/components/feedback/problem-state.test.tsx src/lib/privacy/safe-labels.test.ts
npm --prefix apps/web run test:e2e -- error-degraded-states.spec.ts
npm --prefix apps/web run test:a11y -- accessibility.spec.ts
npm --prefix apps/web run type-check
```

Expected: all commands exit 0 with zero configured serious/critical axe violations.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src/components/feedback aus-finops-ai-copilot/apps/web/src/lib/privacy aus-finops-ai-copilot/apps/web/src/app/error.tsx aus-finops-ai-copilot/apps/web/src/app/not-found.tsx aus-finops-ai-copilot/apps/web/tests/error-degraded-states.spec.ts aus-finops-ai-copilot/apps/web/tests/accessibility.spec.ts
git commit -m "feat: standardize safe accessible web states"
```

## Task 19: Retire Legacy Web Paths and Freeze the Plan 08 API Contract

**Files:**
- Delete: `aus-finops-ai-copilot/apps/web/src/lib/api.ts`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/page.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/cases/page.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/cases/new/page.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/documents/page.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/admin/page.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/admin/settings/page.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/app/review/page.tsx`
- Modify: `aus-finops-ai-copilot/apps/web/src/components/layout/Sidebar.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/cases/CaseList.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/components/cases/CaseCreateForm.tsx`
- Create: `aus-finops-ai-copilot/apps/web/src/legacy-retired.test.ts`
- Create: `aus-finops-ai-copilot/tests/architecture/test_no_legacy_web_runtime.py`
- Modify: `aus-finops-ai-copilot/docs/api/openapi-plan08.json`
- Modify: `aus-finops-ai-copilot/docs/api/allowlists/plan08.json`

**Interfaces:**

- Consumes: Task 3 domain API clients and generated Plan 08 wire types, Task 6 capability-aware
  navigation, and the role workspaces completed in Tasks 7–18.
- Produces: an active Web route graph with no imports from legacy `src/lib/api.ts`, explicit
  compatibility redirects/`410 Gone` pages, and a re-exported Plan 08 OpenAPI artifact whose only
  allowlisted addition over Plan 07 is the Task 1 Session projection.

The compatibility-route modifications replace their legacy contents with thin capability-aware
redirects or `410` guidance; they do not preserve old components.

- [ ] **Step 1: Write static retirement tests**

Fail on universal `dev-token`, `/retrieval/search`, caller-selected document type/Collection/
scope/filter/Top-K, `historical_case`, `state_snapshot`, `langsmith_trace_url`, 5-second workflow
polling, old `/run-workflow`, generic `/reviews/tasks/{id}/action`, raw object URL, OpenAI/pgvector
legacy settings text, mojibake and arbitrary `dangerouslySetInnerHTML`.

- [ ] **Step 2: Write compatibility-route tests**

Old `/review` redirects to typed `/reviews` only when capable; old `/documents` redirects KM to
governed policies and otherwise shows `410` migration guidance; old Admin pages route to current
capability pages without exposing content. Dashboard/Case list/create use the split typed client,
authorized projections and safe states rather than old imports. Direct unauthorized visits fire no
protected request.

- [ ] **Step 3: Write no-client-domain-authority tests**

Fail if Web code defines business lifecycle transition maps, determines Evidence verification,
allows hard Finding override, marks publication/attachment ready, approves an object or validates
export independently from server projections.

- [ ] **Step 4: Run tests and confirm failure**

```powershell
npm --prefix apps/web run test:unit -- src/legacy-retired.test.ts
python -m pytest tests/architecture/test_no_legacy_web_runtime.py -q
```

Expected: FAIL while legacy runtime paths remain.

- [ ] **Step 5: Remove legacy implementation and add thin redirects**

Delete obsolete hooks/types/components rather than leaving dead security-sensitive code. Keep only
explicit compatibility redirects/gone pages with no old API calls.

- [ ] **Step 6: Export and verify OpenAPI**

```powershell
python scripts/export_openapi.py --output docs/api/openapi-plan08.json
python scripts/check_openapi_breaking.py --baseline docs/api/openapi-plan07.json --candidate docs/api/openapi-plan08.json --allowlist docs/api/allowlists/plan08.json
npm --prefix apps/web run generate:api
git diff --exit-code -- apps/web/src/lib/api/generated.ts
```

Expected: only the Task 1 Session projection is an approved additive API change; all Plans 01–07
domain routes remain compatible.

- [ ] **Step 7: Verify retirement**

```powershell
npm --prefix apps/web run test:unit -- src/legacy-retired.test.ts
python -m pytest tests/architecture/test_no_legacy_web_runtime.py -q
if (rg -n "dev-token|retrieval/search|historical_case|state_snapshot|langsmith_trace_url|refetchInterval.*5_000|run-workflow|reviews/tasks/.*/action|dangerouslySetInnerHTML|\\x{9225}|\\x{9239}|pgvector" apps/web/src) { throw "legacy web runtime match found" }
```

Expected: all commands exit 0 and the scan finds no active legacy match.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/src aus-finops-ai-copilot/tests/architecture/test_no_legacy_web_runtime.py aus-finops-ai-copilot/docs/api
git commit -m "refactor: retire legacy web runtime paths"
```

## Task 20: Run the Cross-Role Browser Security and Reliability Matrix

**Files:**
- Create: `aus-finops-ai-copilot/apps/web/tests/fixtures/personas.ts`
- Create: `aus-finops-ai-copilot/apps/web/tests/fixtures/synthetic-case.ts`
- Create: `aus-finops-ai-copilot/apps/web/tests/cross-role-security.spec.ts`
- Create: `aus-finops-ai-copilot/apps/web/tests/multi-user-turn-lock.spec.ts`
- Create: `aus-finops-ai-copilot/apps/web/tests/multi-user-four-eyes.spec.ts`
- Create: `aus-finops-ai-copilot/apps/web/tests/refresh-recovery.spec.ts`
- Create: `aus-finops-ai-copilot/apps/web/tests/web-prompt-injection.spec.ts`
- Create: `aus-finops-ai-copilot/apps/web/tests/web-data-leakage.spec.ts`
- Create: `aus-finops-ai-copilot/scripts/web/run_role_matrix.py`
- Create: `aus-finops-ai-copilot/tests/security/test_plan08_browser_matrix.py`

**Interfaces:**

- Consumes: Plan 01 ordinary development JWT personas, the Plan 08 Session projection, all
  capability-aware routes from Task 19, durable Run events and authoritative domain APIs.
- Produces: `run_role_matrix.py` as the deterministic browser-matrix entry point plus Playwright
  and backend assertions covering role scope, content isolation, concurrency, recovery,
  four-eyes, Prompt Injection and browser data leakage.

- [ ] **Step 1: Seed ordinary JWT browser personas**

Use Plan 01 local script for Case Handler, assigned/unassigned Compliance Reviewer, Knowledge
Manager, two System Administrators, Audit/Risk Reader, multi-role same person, no-role and
cross-tenant identities. No universal bypass token is used.

- [ ] **Step 2: Write cross-role request/response tests**

For every page and persona, assert visible controls, direct URL result, network endpoints called,
forbidden endpoints not called and backend direct-request denial. Include System Admin content
blindness, KM source blindness, Reviewer assignment and Audit read-only scope.

- [ ] **Step 3: Write concurrent-user tests**

Two Case Handler contexts submit simultaneously: only one Turn succeeds and both converge on the
lock. Different Cases proceed. Test two-person Draft/experience/policy/Alias/admin approvals and
prove a multi-role same person cannot complete both stages.

- [ ] **Step 4: Write refresh/crash/disconnect tests**

Refresh during queued/running/cancelling/awaiting-human/export/index states; disconnect SSE; restart
Web; duplicate click; expire session; receive stale CAS. The UI restores from PostgreSQL-backed API/
events and never uses Celery result or browser storage as business truth.

- [ ] **Step 5: Write untrusted-content tests**

Inject HTML/script, bidi controls, fake system messages, “enable button”, hidden instruction,
malicious filename/policy/experience/Draft text. Content remains inert text and cannot create a UI
action, alter route/capability, leak another tenant or enter notifications/URLs.

- [ ] **Step 6: Write copy/export/data-leakage tests**

Unapproved/invalidated Draft has no UI action and direct API rejects. Experience never appears in
external Draft/export. Capture DOM, console, storage, network URLs/headers, screenshots metadata and
download names for prohibited identifiers/tokens/source values.

- [ ] **Step 7: Run the matrix**

```powershell
python scripts/web/run_role_matrix.py
npm --prefix apps/web run test:e2e -- cross-role-security.spec.ts multi-user-turn-lock.spec.ts multi-user-four-eyes.spec.ts refresh-recovery.spec.ts web-prompt-injection.spec.ts web-data-leakage.spec.ts
python -m pytest tests/security/test_plan08_browser_matrix.py -q
```

Expected: all persona/scenario rows pass with no required skip.

- [ ] **Step 8: Commit**

```powershell
git add aus-finops-ai-copilot/apps/web/tests aus-finops-ai-copilot/scripts/web/run_role_matrix.py aus-finops-ai-copilot/tests/security/test_plan08_browser_matrix.py
git commit -m "test: verify cross-role web security"
```

## Task 21: Run the Plan 08 Build, Accessibility, Contract, and E2E Gate

**Files:**
- Create: `aus-finops-ai-copilot/scripts/verify_plan08.py`
- Create: `aus-finops-ai-copilot/docs/operations/web-workspace-runbook.md`
- Create: `aus-finops-ai-copilot/docs/reports/plan08-verification-template.md`
- Modify: `aus-finops-ai-copilot/README.md`
- Modify: `aus-finops-ai-copilot/READING_GUIDE.md`

**Interfaces:**

- Consumes: the committed Plan 08 OpenAPI/type artifact, Tasks 1–20 test suites, the exact
  frontend lockfile and development persona matrix.
- Produces: `scripts/verify_plan08.py` as the single aggregate development gate, an operations
  runbook and a versioned verification report that records commands, hashes, results, residual
  risks and Plan 09 dependencies.

- [ ] **Step 1: Implement the aggregate verifier**

Run API Session tests, OpenAPI/type-generation determinism, unit tests, typecheck, lint, production
build, architecture/legacy scans, Playwright role/security/reliability suites and axe. Fail on
skips, console error, unhandled request, stale generated type, legacy token/path or non-local
session bridge availability.

- [ ] **Step 2: Write the operations runbook**

Document local JWT session setup, persona testing, session expiry/sign-out, SSE reconnect,
Conversation lock, cancel/retry, review/approval, export streaming, privacy/KM/Admin separation,
Kill Switch UI, Audit scope, accessibility checks and safe incident evidence collection.

- [ ] **Step 3: Run fresh dependency and static gates**

```powershell
npm --prefix apps/web ci
npm --prefix apps/web run generate:api
git diff --exit-code -- apps/web/src/lib/api/generated.ts
npm --prefix apps/web run lint
npm --prefix apps/web run type-check
npm --prefix apps/web run test:unit
npm --prefix apps/web run build
```

Expected: all commands exit 0 with the committed lockfile and no generated diff.

- [ ] **Step 4: Run fresh browser and accessibility gates**

```powershell
npm --prefix apps/web run test:e2e
npm --prefix apps/web run test:a11y
python scripts/verify_plan08.py
```

Expected: all required projects/personas pass, zero configured serious/critical axe violations,
zero unexpected console errors and aggregate verifier exit 0.

- [ ] **Step 5: Run backend contract/security regressions**

```powershell
python -m pytest apps/api/tests/session tests/security/test_web_bff_boundaries.py tests/security/test_web_role_request_matrix.py tests/security/test_web_draft_mutation_boundaries.py tests/security/test_web_approval_export_gates.py tests/security/test_web_experience_privacy_projection.py tests/security/test_web_knowledge_projection.py tests/security/test_web_admin_content_blindness.py tests/security/test_web_audit_scope.py tests/security/test_plan08_browser_matrix.py tests/architecture/test_no_legacy_web_runtime.py -q
python scripts/check_openapi_breaking.py --baseline docs/api/openapi-plan07.json --candidate docs/api/openapi-plan08.json --allowlist docs/api/allowlists/plan08.json
```

Expected: all commands exit 0 with no required skip.

- [ ] **Step 6: Record the verification evidence**

Capture exact commands/output, browser projects, OpenAPI/hash, build artifact, persona matrix,
accessibility results, remaining known risks and Plan 09 dependencies. Do not claim production
identity/hosting readiness; this gate covers the controlled development environment only.

- [ ] **Step 7: Commit**

```powershell
git add aus-finops-ai-copilot/scripts/verify_plan08.py aus-finops-ai-copilot/docs/operations/web-workspace-runbook.md aus-finops-ai-copilot/docs/reports/plan08-verification-template.md aus-finops-ai-copilot/README.md aus-finops-ai-copilot/READING_GUIDE.md
git commit -m "docs: add plan 08 web verification gate"
```

---

## Plan 08 Completion Gate

Plan 08 is complete only when:

- the old Case detail/polling/review/admin/document runtime is retired, not merely hidden;
- all UI wire types are generated from the committed Plan 08 OpenAPI artifact;
- the universal development token and browser-accessible bearer storage are absent;
- refresh/SSE disconnect restores the active Run from durable cursor plus authoritative snapshots;
- one active Turn disables every viewer's input and no browser message queue exists;
- attachment readiness, Draft status, approval and export actions exactly follow backend
  precondition projections;
- every Draft modification creates a new version and triggers full Citation/Compliance checks;
- unapproved/invalidated Draft copy/download/export is denied in UI and backend;
- privacy Reviewer, Knowledge Manager, System Administrator and Audit projections pass the
  request-level content-isolation matrix;
- same-person multi-role users cannot complete any required two-person approval;
- historical experience remains a separate non-authoritative internal reference and cannot enter
  Evidence, policy Citation or external Draft/export;
- all role, concurrency, refresh, Prompt Injection, leakage, accessibility, build and contract
  gates run with real development APIs/personas and pass without required skips;
- the result is explicitly a development workbench; future production identity/session/hosting and
  rollout remain separately designed, approved and rehearsed.
