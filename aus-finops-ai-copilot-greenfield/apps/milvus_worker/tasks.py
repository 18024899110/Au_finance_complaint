"""Celery delivery task for trusted Milvus index-job references only."""
from __future__ import annotations

import asyncio
import socket
from typing import Protocol
from uuid import UUID

from apps.worker.worker.celery_app import celery_app


class IndexJobRunner(Protocol):
    # 1. 输入：调用方传入的 self、job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 IndexJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, job_id: UUID) -> None: ...


class MilvusWorkerNotConfigured(RuntimeError):
    """Raised while the approved Milvus worker composition root is unavailable."""


class _FailClosedRunner:
    # 1. 输入：调用方传入的 self、job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 _FailClosedRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, job_id: UUID) -> None:
        raise MilvusWorkerNotConfigured(
            "Milvus worker is not configured; durable job remains available for recovery"
        )


_runner: IndexJobRunner = _FailClosedRunner()


# 1. 输入：调用方传入的 runner。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def configure_index_job_runner(runner: IndexJobRunner) -> None:
    """Install an internal composition-root runner, never an API-supplied object."""
    global _runner
    _runner = runner


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def worker_identity() -> str:
    return socket.gethostname()


# 1. 输入：调用方传入的 job_id。
# 2. 逻辑：处理一个受控的后台作业，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def process_index_job_async(*, job_id: UUID) -> None:
    await _runner.run(job_id=job_id)


# 1. 输入：调用方传入的 job_id。
# 2. 逻辑：处理一个受控的后台作业，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
@celery_app.task(
    name="milvus_worker.tasks.process_index_job",
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
)  # type: ignore[untyped-decorator]
def process_index_job(job_id: str) -> None:
    """Load the durable job by ID; queue messages contain no tenant or content data."""
    asyncio.run(process_index_job_async(job_id=UUID(job_id)))
