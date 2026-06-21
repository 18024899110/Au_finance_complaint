FROM python:3.12-slim

# System dependencies for psycopg2, unstructured, etc.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ── Dependencies ──────────────────────────────────────────────────────────────
COPY apps/worker/requirements.txt apps/worker/requirements.txt
RUN pip install --no-cache-dir -r apps/worker/requirements.txt

# ── Application ───────────────────────────────────────────────────────────────

# Copy shared packages (graph, schemas, ingestion, evaluation) as `packages.*`
COPY packages/ packages/

# Copy API package so `app.*` (ORM models, services) is importable
COPY apps/api/ apps/api/

# Worker application
COPY apps/worker/ apps/worker/

ENV PYTHONPATH=/app:/app/apps/api:/app/apps/worker

WORKDIR /app/apps/worker

RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser
USER appuser

# Default: run both ingestion and workflow queues
CMD ["celery", "-A", "worker.celery_app:celery_app", "worker", \
     "--queues=ingestion,workflow", "--concurrency=2", "--loglevel=info"]
