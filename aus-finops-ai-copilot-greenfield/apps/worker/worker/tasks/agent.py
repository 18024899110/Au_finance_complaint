"""Interactive Agent task contract.

The task receives only a Run identifier. Trusted tenant, Case and actor scope must be loaded by a
runtime domain adapter after delivery; callers cannot place them in the queue payload.
"""

from __future__ import annotations

import asyncio
import socket
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.worker.worker.celery_app import celery_app
from apps.worker.worker.runtime.executor import (
    PostgresRunExecutor,
    RunExecutorConfig,
    build_postgres_run_executor,
)


class RunTaskExecutor(Protocol):
    # 1. 输入：调用方传入的 self、run_id、worker_id。
    # 2. 逻辑：执行受控的后台工作，并遵守 RunTaskExecutor 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def execute(self, *, run_id: UUID, worker_id: str) -> None: ...


class RuntimeNotConfigured(RuntimeError):
    """Raised until the Plan 02 runtime domain adapter is wired in."""


class _FailClosedExecutor:
    # 1. 输入：调用方传入的 self、run_id、worker_id。
    # 2. 逻辑：执行受控的后台工作，并遵守 _FailClosedExecutor 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def execute(self, *, run_id: UUID, worker_id: str) -> None:
        raise RuntimeNotConfigured("Run execution adapter is not configured")


_executor: RunTaskExecutor = _FailClosedExecutor()


# 1. 输入：调用方传入的 executor。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def configure_run_task_executor(executor: RunTaskExecutor) -> None:
    """Install the composition-root adapter; never exposed through an API request."""
    global _executor
    _executor = executor


# 1. 输入：调用方传入的 session_factory、config、worker_checkpoint_database_url。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 PostgresRunExecutor；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def configure_postgres_run_task_executor(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    config: RunExecutorConfig,
    worker_checkpoint_database_url: str,
) -> PostgresRunExecutor:
    """Install the trusted PostgreSQL executor from Worker-process configuration."""
    executor = build_postgres_run_executor(
        session_factory=session_factory,
        config=config,
        worker_checkpoint_database_url=worker_checkpoint_database_url,
        clock=lambda: datetime.now().astimezone(),
    )
    configure_run_task_executor(executor)
    return executor


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def worker_identity() -> str:
    return socket.gethostname()


# 1. 输入：调用方传入的 run_id、worker_id。
# 2. 逻辑：执行受控的后台工作，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def execute_run_async(*, run_id: UUID, worker_id: str) -> None:
    await _executor.execute(run_id=run_id, worker_id=worker_id)


# 1. 输入：调用方传入的 run_id。
# 2. 逻辑：执行受控的后台工作，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
@celery_app.task(
    name="worker.tasks.agent.execute_run",
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
)  # type: ignore[untyped-decorator]
def execute_run(run_id: str) -> None:
    """Deliver a single trusted Run reference to the runtime adapter."""
    asyncio.run(execute_run_async(run_id=UUID(run_id), worker_id=worker_identity()))
