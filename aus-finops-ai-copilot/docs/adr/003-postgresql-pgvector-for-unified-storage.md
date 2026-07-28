# ADR 003 — PostgreSQL + pgvector for Unified Relational and Vector Storage

**Date:** 2026-03-27
**Status:** Superseded by ADR 005 (2026-07-28)

> Historical decision only. The target architecture now keeps PostgreSQL as the
> business source of truth and uses Milvus as the only active retrieval database.
> See `005-milvus-hybrid-retrieval-index.md`.

## Context

The system needs both relational storage (cases, users, audit logs) and vector storage (document chunk embeddings for semantic search). We need to decide whether to use separate systems.

## Options Considered

1. **PostgreSQL + pgvector** — unified storage; vector search within PostgreSQL
2. **PostgreSQL + Pinecone/Weaviate** — separate dedicated vector DB
3. **PostgreSQL + Qdrant** — open-source dedicated vector DB

## Decision

PostgreSQL 16 + pgvector for both relational and vector storage.

## Rationale

- **Operational simplicity**: One database system to monitor, back up, and secure. In a regulated financial environment, reducing the number of data stores reduces compliance surface area.
- **Transactional consistency**: Citation records, chunk references, and retrieval logs can be written in the same transaction as case records. Separate vector DBs introduce eventual consistency issues.
- **Row-level security**: PostgreSQL's RLS can enforce tenant isolation on chunk queries — critical for a multi-tenant financial platform where data leakage between tenants is a regulatory risk.
- **Hybrid retrieval**: `pg_trgm` extension enables BM25-style keyword matching alongside pgvector's cosine similarity — hybrid search in a single query.
- **AWS compatibility**: RDS PostgreSQL supports pgvector — the local and production storage stack are identical.

## Consequences

- Very large chunk tables (millions of rows) require careful index tuning (HNSW index on the embedding column).
- pgvector's ANN search is not as fast as purpose-built vector DBs at extreme scale. For the expected document corpus size in a single financial institution's tenant, this is not a concern.
- Alembic migrations must handle the `vector` column type — supported in pgvector's SQLAlchemy integration.
