-- AUS FinOps AI Copilot — database initialisation
-- Runs once on first PostgreSQL container start.
-- Enables pgvector extension and creates schema.
-- Full table definitions managed by Alembic migrations (Phase 2).

-- Enable pgvector
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS pg_trgm;  -- for BM25-style keyword search

-- Confirm setup
SELECT 'pgvector ' || extversion AS extension_version
FROM pg_extension
WHERE extname = 'vector';
