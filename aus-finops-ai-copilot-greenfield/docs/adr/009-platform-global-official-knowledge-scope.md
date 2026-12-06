# ADR 009: Platform-Global Official Knowledge Scope

## Status

Accepted on 2026-08-17.

## Context

Official source allowlists and official snapshots are global platform governance objects. Their
authoritative processing and retrieval projections must not be attributed to an arbitrary customer
tenant. At the same time, a global storage scope must never give a Case, Agent, or human broad
access to official content.

## Decision

Mixed source and indexing records use an explicit ownership discriminator:

- `scope_kind=tenant` requires a non-null `tenant_id`.
- `scope_kind=platform` requires `tenant_id=NULL`.

Official sources, snapshots, source versions, pages, chunks, chunk relations, index manifests,
index jobs, Strong verification/reconciliation records, and their transactional Outbox Events use
`platform` scope. No fake technical tenant or customer tenant is created for this purpose.

Case attachments, Case fields, tenant policies, tenant experience, Evidence items, Drafts, Cases,
Conversations, Runs, and all Case-bound records remain tenant-scoped. A platform-scoped source may
not have a `case_id`; a tenant source cannot be indexed into an official collection, and an official
platform source cannot be indexed into a tenant collection.

The `official_policy_chunks` Milvus schema remains tenantless. Its data is a rebuildable projection,
not an authorization system. A Policy retrieval request still requires trusted Tool Gateway Case
scope, an approved Official Authority Scope resolving exact source IDs, authority/jurisdiction,
version and effective-date filtering, approved/active lifecycle states, and PostgreSQL final
candidate validation before text is hydrated.

## Consequences

Schema migrations, ORM types and source-index planning validate ownership at every boundary.
Composite foreign keys that assume a tenant-owned source are replaced only where necessary by
scope-safe source/version references. Case-only tables keep their non-null tenant constraints.

This change improves truthful ownership modelling without changing business access semantics.
Migrations are forward-only for the development schema; a future production migration and rollout
remain separately designed and approved.
