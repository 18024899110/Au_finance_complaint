"""Celery delivery task for a durable official-source sync job."""

from __future__ import annotations

import asyncio
from typing import Protocol
from uuid import UUID

from apps.worker.worker.celery_app import celery_app


class OfficialSyncRunner(Protocol):
    # 1. 输入：调用方传入的 self、sync_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 OfficialSyncRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, sync_job_id: UUID) -> None: ...


class OfficialSyncNotConfigured(RuntimeError):
    """The composition root must configure official synchronization explicitly."""


class _FailClosedRunner:
    # 1. 输入：调用方传入的 self、sync_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 _FailClosedRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, sync_job_id: UUID) -> None:
        del sync_job_id
        raise OfficialSyncNotConfigured(
            "Official policy synchronization is not configured; the durable job remains recoverable"
        )


_runner: OfficialSyncRunner = _FailClosedRunner()


# 1. 输入：调用方传入的 runner。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def configure_official_sync_runner(runner: OfficialSyncRunner) -> None:
    global _runner
    _runner = runner


# 1. 输入：调用方传入的 sync_job_id。
# 2. 逻辑：同步受批准的来源内容，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
@celery_app.task(
    name="worker.tasks.official_policy_sync.sync_source",
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
)  # type: ignore[untyped-decorator]
def sync_source(sync_job_id: str) -> None:
    """Accept only the durable PostgreSQL job identity from the Outbox."""
    asyncio.run(_runner.run(sync_job_id=UUID(sync_job_id)))
