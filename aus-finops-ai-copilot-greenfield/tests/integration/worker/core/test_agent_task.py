import inspect
from uuid import UUID, uuid4

import pytest

from apps.worker.worker.celery_app import celery_app
from apps.worker.worker.tasks.agent import (
    configure_run_task_executor,
    execute_run,
    execute_run_async,
)


class RecordingExecutor:
    def __init__(self) -> None:
        self.calls: list[tuple[UUID, str]] = []

    async def execute(self, *, run_id: UUID, worker_id: str) -> None:
        self.calls.append((run_id, worker_id))


@pytest.mark.asyncio
async def test_agent_task_adapter_accepts_only_run_id_and_loads_no_caller_scope() -> None:
    executor = RecordingExecutor()
    configure_run_task_executor(executor)
    run_id = uuid4()

    await execute_run_async(run_id=run_id, worker_id="worker-test")

    assert executor.calls == [(run_id, "worker-test")]


def test_agent_task_is_routed_to_interactive_queue_without_result_backend() -> None:
    assert tuple(inspect.signature(execute_run).parameters) == ("run_id",)
    assert celery_app.conf.task_routes["worker.tasks.agent.execute_run"] == {
        "queue": "agent_interactive"
    }
    assert celery_app.conf.task_ignore_result is True
    assert celery_app.conf.result_backend is None
