# AUS FinOps AI Copilot Greenfield Rules

Before planning or editing, read:

`../docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`

That specification is the product and security source of truth. This project is a greenfield
implementation: do not import code, schemas, migrations, credentials, or runtime behavior from
the legacy `../aus-finops-ai-copilot/` project.

- PostgreSQL is business truth. Milvus is a rebuildable search replica, never an authority.
- Deterministic code enforces authorization, tenant scope, state machines, approvals, budgets,
  audit, idempotency and export gates. Prompts do not.
- Keep code small, explicit, typed and test-first. Do not remove required security or recovery
  behavior in the name of simplicity.
- Do not invent unapproved model, retrieval, OCR, privacy, capacity or retention parameters.
- Record actual verification in `../测试记录.md` and failures/resolutions in `../错误记录.md`.
- Do not modify the legacy project as part of this greenfield build.

