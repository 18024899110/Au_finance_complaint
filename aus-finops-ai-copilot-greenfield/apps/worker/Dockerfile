FROM python:3.12.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN addgroup --system app && adduser --system --ingroup app app

WORKDIR /app

COPY requirements.lock /tmp/requirements.lock
RUN python -m pip install --requirement /tmp/requirements.lock

COPY apps /app/apps
COPY packages /app/packages

USER app

CMD ["python", "-m", "apps.worker.worker.processes", "agent-interactive", "--queue", "agent_interactive"]
