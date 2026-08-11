# 0006 Conversation Reliable Runtime Migration

## Scope

`0006_conversation_reliable_runtime` creates the PostgreSQL business records for the
Plan 02 runtime: Conversation, encrypted message and summary envelopes, Turn, Run,
idempotent Run operation, interrupt, durable run event, and Transactional Outbox.

The original Plan 02 file sequence reserved `0003` for this work. Plan 01 subsequently
used revisions `0003` to `0005` for approved platform-security work. The migration is
therefore revision `0006` with `down_revision = 0005`; this is a linear-history adjustment
only, not a change to the approved product or security semantics.

This is a development-environment migration. It is not a production cutover or a legacy
data migration.

## Upgrade

Run Alembic from `apps/api` so its relative `script_location` resolves correctly:

```powershell
..\..\.venv\Scripts\python.exe -m alembic -c alembic.ini upgrade head
..\..\.venv\Scripts\python.exe -m alembic -c alembic.ini current
```

The migration is transactional. If creating a table, constraint, index, trigger, or the
`migration_runs` entry fails, PostgreSQL rolls back the complete revision. Correct the
infrastructure cause and rerun `upgrade head`; do not manually create partial runtime tables.

`migration_runs` records one `0006/conversation_reliable_runtime_schema` row with zero
input and output records and a deterministic checksum. Zero is intentional: this revision
does not backfill `workflow_runs`, `workflow_steps`, citations, reviews, or legacy LLM output.

## Verification

Use only a dedicated development or test database. The integration suite refuses database names
that do not end in `_test`.

```sql
SELECT version_num FROM alembic_version;

SELECT revision, batch_key, input_count, output_count, checksum, status
FROM migration_runs
WHERE revision = '0006';

SELECT indexname, indexdef
FROM pg_indexes
WHERE tablename IN ('conversation_turns', 'conversation_messages', 'agent_runs', 'outbox_events')
ORDER BY tablename, indexname;

SELECT tgrelid::regclass AS table_name, tgname
FROM pg_trigger
WHERE tgname IN (
  'conversation_messages_immutable',
  'conversation_summaries_immutable',
  'run_events_immutable',
  'run_operations_completed_immutable'
)
ORDER BY table_name;
```

The expected head is `0006`. The migration test verifies the one-active-Turn partial unique
index, encrypted-record append-only triggers, global `BIGINT` event cursor, operation and Outbox
idempotency keys, checkpoint-thread identity, retry-safe migration execution, and downgrade guard.

## Legacy Treatment

No existing `workflow_runs`, `workflow_steps`, legacy citations, review tasks, Case records, or
old LLM output is copied or repointed. They remain legacy references under their existing schema.
New Plan 02 services create and use only the new runtime tables.

## Rollback and Forward Fix

Downgrade to `0005` is permitted only while every new runtime table is empty. Once a Conversation,
message, Turn, Run, event, Outbox row, interrupt, summary, or Run operation exists, the migration
raises `refuse downgrade` and preserves the records.

After runtime data exists, use a new forward migration to repair the schema. Do not delete runtime
records to force a downgrade, and do not remove append-only triggers as an operational workaround.
