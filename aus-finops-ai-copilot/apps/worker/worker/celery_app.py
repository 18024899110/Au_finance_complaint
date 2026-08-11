"""
Celery application factory for AUS FinOps AI Copilot background workers.

Queues:
  - ingestion:   document parsing, chunking, embedding, vector indexing
  - workflow:    LangGraph workflow execution (Phase 5)
  - evaluation:  offline evaluation jobs (Phase 10)

The worker is stateless: all shared state lives in PostgreSQL and Redis.
Retries are idempotent — tasks check database state before re-processing.
"""
import os

import structlog
from celery import Celery

logger = structlog.get_logger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")


def create_celery_app() -> Celery:
    app = Celery(
        "finops-worker",
        broker=REDIS_URL,
    )

    app.conf.update(
        # Task serialization
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        # Timezone (AEST for Australian financial services)
        timezone="Australia/Sydney",
        enable_utc=True,
        # Routing — each logical queue has separate concurrency
        task_routes={
            "worker.tasks.ingestion.*": {"queue": "ingestion"},
            "worker.tasks.workflow.*":  {"queue": "workflow"},
            "worker.tasks.agent.*": {"queue": "agent_interactive"},
            "worker.tasks.evaluation.*": {"queue": "evaluation"},
        },
        task_annotations={"worker.tasks.agent.execute_run": {"ignore_result": True}},
        # Reliability
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_max_retries=3,
        task_default_retry_delay=30,
        # Result expiry
        result_expires=86_400,  # 24 hours
    )

    return app


celery_app = create_celery_app()

# Explicitly import task modules so Celery registers them at startup.
# autodiscover_tasks(["worker.tasks"]) looks for worker.tasks.tasks which
# doesn't exist — explicit imports are the reliable alternative.
import worker.tasks.ingestion  # noqa: E402, F401
import worker.tasks.workflow  # noqa: E402, F401
