"""Celery configuration for delivery only; PostgreSQL remains business truth."""

from __future__ import annotations

import os

from celery import Celery  # type: ignore[import-untyped]
from kombu import Queue  # type: ignore[import-untyped]


# 1. 输入：调用方传入的 broker_url。
# 2. 逻辑：创建新的领域记录或任务，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Celery；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def create_celery_app(*, broker_url: str | None = None) -> Celery:
    """Create a broker-only Celery application with explicit task routes."""
    app = Celery(
        "aus_finops_worker",
        broker=broker_url or os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
    )
    app.conf.update(
        task_ignore_result=True,
        task_routes={
            "worker.tasks.agent.execute_run": {"queue": "agent_interactive"},
            "worker.tasks.attachment_processing.process_attachment": {
                "queue": "attachment_processing"
            },
            "milvus_worker.tasks.process_index_job": {"queue": "milvus_indexing"},
            "worker.tasks.experience_rescan.process_rescan": {"queue": "experience_rescan"},
            "worker.tasks.official_policy_sync.sync_source": {"queue": "official_policy_sync"},
            "worker.tasks.export.render_export": {"queue": "export_render"},
        },
        task_queues=(
            Queue("agent_interactive"),
            Queue("agent_background"),
            Queue("attachment_processing"),
            Queue("milvus_indexing"),
            Queue("experience_rescan"),
            Queue("official_policy_sync"),
            Queue("export_render"),
        ),
        task_create_missing_queues=False,
        task_default_queue="agent_background",
        task_serializer="json",
        accept_content=["json"],
        result_backend=None,
    )
    return app


celery_app = create_celery_app()
