FROM nvidia/cuda:12.8.0-base-ubuntu24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DEFAULT_TIMEOUT=1200 \
    PIP_RETRIES=5 \
    PYTHONPATH=/app

RUN apt-get update \
    && apt-get install --yes --no-install-recommends python3 python3-pip \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY services/reranker-evaluation/requirements.lock /tmp/reranker-requirements.lock
RUN --mount=type=cache,target=/root/.cache/pip \
    python3 -m pip install --break-system-packages --requirement /tmp/reranker-requirements.lock

COPY packages/evaluation /app/packages/evaluation
COPY packages/goldset /app/packages/goldset
COPY packages/ingestion /app/packages/ingestion
COPY packages/file_safety /app/packages/file_safety
COPY packages/schemas /app/packages/schemas
COPY packages/retrieval /app/packages/retrieval
COPY artifacts/evaluation /app/artifacts/evaluation
COPY artifacts/goldset /app/artifacts/goldset
COPY scripts/evaluation /app/scripts/evaluation

RUN useradd --create-home --uid 10001 app
USER app

CMD ["python3", "scripts/evaluation/verify_reranker_runtime.py"]
