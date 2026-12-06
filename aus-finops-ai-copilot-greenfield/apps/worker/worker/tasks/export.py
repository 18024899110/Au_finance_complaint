"""Celery entry point for an export job reference only."""

from __future__ import annotations

import asyncio
from typing import Protocol
from uuid import UUID

from apps.worker.worker.celery_app import celery_app


class ExportRunner(Protocol):
    # 1. 输入：调用方传入的 self、export_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 ExportRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, export_job_id: UUID) -> None: ...


class ExportRunnerNotConfigured(RuntimeError):
    """The durable job stays recoverable until the composition root is configured."""


class _FailClosedRunner:
    # 1. 输入：调用方传入的 self、export_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 _FailClosedRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, export_job_id: UUID) -> None:
        del export_job_id
        raise ExportRunnerNotConfigured("Export Worker is not configured")


_runner: ExportRunner = _FailClosedRunner()


# 1. 输入：调用方传入的 runner。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def configure_export_runner(runner: ExportRunner) -> None:
    global _runner
    _runner = runner


# 1. 输入：调用方传入的 export_job_id。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
@celery_app.task(
    name="worker.tasks.export.render_export",
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
)  # type: ignore[untyped-decorator]
def render_export(export_job_id: str) -> None:
    """The Outbox supplies one durable job identity, never Draft or approval content."""
    asyncio.run(_runner.run(export_job_id=UUID(export_job_id)))
