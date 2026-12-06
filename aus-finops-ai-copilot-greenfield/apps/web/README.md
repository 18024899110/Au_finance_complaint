# Greenfield Web Workspace Slice

This directory contains the first bounded Plan 08 presentation slice. It is a Next.js 15 and
TypeScript application intended for the controlled development environment only.

## What is implemented

- A responsive three-pane Case workspace at `/cases/{caseId}/workspace`.
- Attachment processing and page-quality status projections.
- Active Evidence Ledger projections.
- The latest immutable Draft and its effective Compliance summary.
- Capability-union navigation labels for the five approved human roles.
- A narrowly typed API client mapped to the currently committed Plan 06 OpenAPI routes.

The UI deliberately does **not** create a browser authentication scheme, read a bearer token from
browser storage, select a Milvus collection, calculate attachment readiness, or enable Draft,
approval, copy, or export actions locally. The backend remains the authority for all of those
decisions.

## Local verification

Node.js is supplied by the Codex desktop runtime in this workspace. After dependencies are
installed, run from the repository root:

```powershell
pnpm --dir apps/web install --frozen-lockfile
pnpm --dir apps/web type-check
pnpm --dir apps/web build
```

The live workspace uses the development-only session bridge and BFF. The browser sends no bearer
token and does not use `NEXT_PUBLIC_*` authentication settings. A controlled local token may be
exchanged for an HttpOnly, SameSite cookie through `POST /api/auth/local`; the BFF then forwards
only explicitly allowlisted read projections to the backend. Outside development, the bridge is
disabled and the page fails closed.

## Current API mappings

| Panel | Governed API projection |
| --- | --- |
| Conversation | `GET /api/v1/cases/{case_id}/conversation` |
| Attachments | `GET /api/v1/cases/{case_id}/attachments` |
| Evidence | `GET /api/v1/cases/{case_id}/evidence` |
| Draft | `GET /api/v1/cases/{case_id}/drafts` |
| Compliance | `GET /api/v1/drafts/{draft_version_id}/compliance` |

The generated Plan 08 client, SSE, Case list, mutations,
review queues and management workspaces remain separate Plan 08 work. This slice makes no claim
that those operations are enabled.
