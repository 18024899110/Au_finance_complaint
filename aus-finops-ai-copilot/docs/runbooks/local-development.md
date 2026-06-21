# Local Development Runbook

## Prerequisites

| Tool | Minimum Version | Purpose |
|------|----------------|---------|
| Docker Desktop | 4.x | Container runtime for infrastructure |
| Python | 3.12 | API and worker |
| Node.js | 22 | Frontend |
| pip | 24+ | Python package management |
| npm | 10+ | Frontend package management |

## First-time setup

### 1. Configure environment

```bash
# From monorepo root (aus-finops-ai-copilot/)
cp .env.example .env
# Then edit .env and set: OPENAI_API_KEY=sk-...

# Also set up the API .env (used by alembic and local uvicorn)
cp apps/api/.env.example apps/api/.env
# Edit apps/api/.env and set: OPENAI_API_KEY=sk-...
```

### 2. Start infrastructure

```bash
# From monorepo root
docker compose up -d db redis minio minio-init
```

Wait for services to be healthy:
```bash
docker compose ps
```

### 3. Run database migrations

```bash
cd apps/api
alembic upgrade head
```

Then seed the database with demo data:
```bash
# From monorepo root
DATABASE_URL=postgresql+asyncpg://copilot:copilot@localhost:5432/copilot python scripts/seed.py
```

### 4. Start the API

```bash
cd apps/api
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Verify: http://localhost:8000/health

### 5. Start the worker

```bash
cd apps/worker
pip install -r requirements.txt
# Worker needs to find packages/ and apps/api/
export PYTHONPATH=$(cd .. && pwd):$(cd ../api && pwd)
celery -A worker.celery_app:celery_app worker \
  --queues=ingestion,workflow \
  --concurrency=2 \
  --loglevel=info
```

### 6. Start the frontend

```bash
cd apps/web
npm install
npm run dev
```

Verify: http://localhost:3000

---

## Docker Compose (full stack)

To run the entire platform in Docker:

```bash
# Build and start all services
docker compose up --build

# Or start specific services
docker compose up -d db redis minio api worker web

# Run migrations inside the API container
docker compose run --rm api alembic upgrade head

# Seed demo data
docker compose run --rm api python /app/scripts/seed.py
```

---

## Development URLs

| Service | URL | Credentials |
|---------|-----|-------------|
| API | http://localhost:8000 | Bearer dev-token |
| API Docs | http://localhost:8000/docs | — |
| Frontend | http://localhost:3000 | — |
| MinIO Console | http://localhost:9001 | minioadmin / minioadmin |
| PostgreSQL | localhost:5432 | copilot / copilot / copilot |

## Testing API with dev token

All API endpoints accept `Authorization: Bearer dev-token` in `local` and `staging` environments.
This stub user has admin role and belongs to the demo tenant (UUID `00000000-0000-0000-0000-000000000010`).

```bash
curl -H "Authorization: Bearer dev-token" http://localhost:8000/health
curl -H "Authorization: Bearer dev-token" http://localhost:8000/api/v1/cases
```

## Running the evaluation benchmark

```bash
# From monorepo root — requires OPENAI_API_KEY and DATABASE_URL
EVALUATE_INLINE=true python scripts/evaluate.py --examples 5
```

## Common issues

**PostgreSQL connection refused**: Ensure `docker compose up -d db` has completed and the healthcheck passes (`docker compose ps`).

**pgvector extension missing**: The `pgvector/pgvector:pg16` image includes the extension. Run `alembic upgrade head` — the migration calls `CREATE EXTENSION IF NOT EXISTS vector`.

**MinIO bucket missing**: Run `docker compose up -d minio-init` to recreate buckets.

**Worker not picking up tasks**: Verify Redis is running and `REDIS_URL` in the environment points to `redis://localhost:6379/0`.

**`app.config` import error in worker**: Ensure `PYTHONPATH` includes both the monorepo root AND `apps/api/` so `from app.config import get_settings` resolves correctly. In Docker this is set automatically.

**`SECRET_KEY` missing error on startup**: Set `SECRET_KEY` in `apps/api/.env`. Any non-empty string works for local dev.
