"""Celery delivery for an already durable experience rescan job reference."""

from __future__ import annotations

import asyncio
from typing import Protocol
from uuid import UUID

from apps.worker.worker.celery_app import celery_app


class ExperienceRescanRunner(Protocol):
    # 1. 输入：调用方传入的 self、rescan_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 ExperienceRescanRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, rescan_job_id: UUID) -> None: ...


class ExperienceRescanNotConfigured(RuntimeError):
    pass


class _FailClosedRunner:
    # 1. 输入：调用方传入的 self、rescan_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 _FailClosedRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, rescan_job_id: UUID) -> None:
        del rescan_job_id
        raise ExperienceRescanNotConfigured("Experience rescan is not configured; job remains recoverable")


_runner: ExperienceRescanRunner = _FailClosedRunner()


# 1. 输入：调用方传入的 runner。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def configure_experience_rescan_runner(runner: ExperienceRescanRunner) -> None:
    global _runner
    _runner = runner


# 1. 输入：调用方传入的 rescan_job_id。
# 2. 逻辑：处理一个受控的后台作业，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
@celery_app.task(
    name="worker.tasks.experience_rescan.process_rescan",
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
)  # type: ignore[untyped-decorator]
def process_rescan(rescan_job_id: str) -> None:
    asyncio.run(_runner.run(rescan_job_id=UUID(rescan_job_id)))
