# ADR 010: Official Snapshot Lifecycle Projection

## Status

Accepted on 2026-08-17.

## Context

Official policy snapshots are immutable source-version records. Their approval, staging, activation,
supersession and withdrawal must still move over time. Updating fields on the immutable snapshot
would lose the reviewed historical state and contradict the append-only record rule.

## Decision

`official_snapshots` remains the immutable identity, content-hash, effective-date and sanitized
object reference. `official_snapshot_lifecycle_states` is the CAS-protected current-state
projection, and `official_snapshot_lifecycle_events` is the append-only transition history.

A Compliance Reviewer can approve only a safely processed pending snapshot. The same PostgreSQL
transaction records the approval event, changes the projection to `approved/pending_index`, and
creates the authoritative index plan and Outbox events. The immutable snapshot is not updated.

After a matching platform-scoped Strong reconciliation, a technical service account atomically
sets the new projection to `active`, supersedes the old projection, switches the source's
current/pending pointers and schedules idempotent old-version retirement jobs. A failed or stale
attempt leaves the prior current snapshot authoritative.

Readers, Authority Scope validation and the Milvus Worker use the lifecycle projection, not the
initial status fields retained on immutable snapshot rows.

## Consequences

The migration backfills a state/event pair for existing development snapshots and makes lifecycle
events append-only in PostgreSQL. This is an internal implementation refinement: it does not change
the confirmed approval, access, tenant isolation or official-source governance rules.
