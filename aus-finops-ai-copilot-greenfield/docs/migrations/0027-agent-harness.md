# 0027 Agent Harness Persistence

## Scope

This migration adds the reference-only persistence foundation for Plan 05:

- validated execution-plan versions;
- budget accounts and immutable charge events;
- immutable context, model, and tool invocation manifests;
- encrypted conversation summaries with immutable source ranges;
- Case Facts scan manifests, immutable covered-source rows, and a mutable current-manifest pointer;
- reference/hash/result columns on `agent_runs`.

It does not activate the Agent runtime, configure a model, select a budget limit, migrate legacy
workflow payloads, or copy any prompt, query, source, Draft, tool input/output, or model output
into the new records.

## Apply and Retry

Run migrations using the configured development database connection:

```powershell
.\.venv\Scripts\alembic.exe -c apps\api\alembic.ini upgrade head
```

Alembic records `0027_agent_harness` only after the transaction completes. A failed attempt rolls
back atomically and can be retried after its cause is corrected. Re-running `upgrade head` after a
successful run is a no-op.

## Rollback

Downgrade to `0026_official_validators` is permitted only when every table introduced by this
migration is empty and no PostgreSQL `checkpoints` rows exist. This protects durable execution and
audit history. If any such record exists, use a forward repair migration; do not delete records or
disable immutability triggers to force a downgrade.

```powershell
.\.venv\Scripts\alembic.exe -c apps\api\alembic.ini downgrade 0026_official_validators
```
