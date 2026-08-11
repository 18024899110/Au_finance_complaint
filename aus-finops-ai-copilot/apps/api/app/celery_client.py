"""
Lightweight Celery client for the API service.

The API only *sends* tasks — it never consumes them.
We create a minimal Celery app pointed at the same Redis broker so that
send_task() can dispatch without importing the worker package.
"""
import os

from celery import Celery

_REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

celery_client = Celery(
    "finops-api-client",
    broker=_REDIS_URL,
)

celery_client.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_ignore_result=True,
)
