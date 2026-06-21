FROM python:3.12-slim AS base

# System dependencies for asyncpg, psycopg2, unstructured, etc.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ── Dependencies layer (cached unless requirements change) ────────────────────
FROM base AS deps
COPY apps/api/requirements.txt apps/api/requirements.txt
RUN pip install --no-cache-dir -r apps/api/requirements.txt

# ── Application layer ─────────────────────────────────────────────────────────
FROM deps AS app

# Copy shared packages first (changes less often)
COPY packages/ packages/

# Copy API application
COPY apps/api/ apps/api/

# Copy seed / utility scripts (used via `docker compose run --rm api python scripts/seed.py`)
COPY scripts/ scripts/

# packages/ must be on PYTHONPATH so `from packages.xxx import ...` works
ENV PYTHONPATH=/app

WORKDIR /app/apps/api

# Non-root user for security
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
