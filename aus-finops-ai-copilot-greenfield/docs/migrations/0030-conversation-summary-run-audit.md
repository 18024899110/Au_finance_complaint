# 0030 Conversation Summary Run Audit

## Purpose

Adds `created_by_run_id` to `conversation_summaries` and binds newly created summaries to the
tenant-scoped Agent Run that produced them. This makes Worker replay idempotent and gives context
hydration an auditable origin without storing message text in audit records.

## Upgrade

The migration is additive. Existing summary rows retain a `NULL` origin because it cannot be
reconstructed safely. Runtime summary hydration must reject those legacy rows; it must not invent a
creating Run. New rows are written only by `ConversationSummaryService`, which always supplies a
trusted Run ID. The `(tenant_id, created_by_run_id)` uniqueness constraint permits one summary per
completed Run.

## Retry and rollback

PostgreSQL applies the DDL transactionally, so a failed upgrade leaves the previous revision in
place. The migration can be retried after correcting the failure. Downgrade is only appropriate for
a disposable development database with no summary rows created at this revision; otherwise use a
forward repair so audit provenance is retained.
