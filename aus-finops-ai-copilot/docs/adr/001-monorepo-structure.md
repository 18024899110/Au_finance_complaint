# ADR 001 — Monorepo with Apps/Packages Structure

**Date:** 2026-03-27
**Status:** Accepted

## Context

The system has multiple runtime services (API, frontend, worker) and shared logic (schemas, prompts, constants, evaluation). We need to decide how to organise the repository.

## Options Considered

1. **Separate repositories** — one repo per service
2. **Monorepo with flat structure** — all code at root level
3. **Monorepo with apps/packages separation** — explicit boundary between runnable services and shared libraries

## Decision

Option 3: monorepo with `apps/` (runnable services) and `packages/` (shared libraries).

```
apps/api         — FastAPI service (runs in production)
apps/web         — Next.js frontend (runs in production)
apps/worker      — Celery worker (runs in production)

packages/schemas    — shared Pydantic/TypeScript schemas
packages/prompts    — prompt templates
packages/shared     — constants and utilities
packages/evaluation — evaluation harness
```

## Rationale

- **Schema consistency**: `ComplaintWorkflowState` is used by the API, worker, and agent. A shared package prevents divergence.
- **Prompt versioning**: Prompts change frequently during iteration. Keeping them in a versioned package enables A/B testing via LangSmith.
- **Developer experience**: Single `git clone`, unified CI/CD pipeline, easy cross-service refactoring.
- **Deployment independence**: Each app has its own `Dockerfile` and `requirements.txt` — services deploy independently.

## Consequences

- Developers must be careful about cross-app imports (apps should never import from other apps).
- CI pipeline must run per-app tests independently.
- Shared package changes require re-testing dependent apps.
