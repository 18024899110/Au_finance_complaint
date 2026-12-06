import inspect
from uuid import UUID, uuid4

import pytest

from apps.milvus_worker.tasks import (
    configure_index_job_runner,
    process_index_job,
    process_index_job_async,
)
from apps.worker.worker.celery_app import celery_app


class _Runner:
    def __init__(self) -> None:
        self.job_ids: list[UUID] = []

    async def run(self, *, job_id: UUID) -> None:
        self.job_ids.append(job_id)


@pytest.mark.asyncio
async def test_index_task_receives_only_job_id() -> None:
    runner = _Runner()
    configure_index_job_runner(runner)
    job_id = uuid4()

    await process_index_job_async(job_id=job_id)

    assert runner.job_ids == [job_id]


def test_index_task_uses_the_dedicated_queue_without_a_result_backend() -> None:
    assert tuple(inspect.signature(process_index_job).parameters) == ("job_id",)
    assert celery_app.conf.task_routes["milvus_worker.tasks.process_index_job"] == {
        "queue": "milvus_indexing"
    }
    assert celery_app.conf.task_ignore_result is True
    assert celery_app.conf.result_backend is None
