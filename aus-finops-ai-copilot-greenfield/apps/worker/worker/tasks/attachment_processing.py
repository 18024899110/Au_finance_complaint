"""Celery delivery task for durable attachment processing jobs."""
from __future__ import annotations

import asyncio
from typing import Protocol
from uuid import UUID

from apps.worker.worker.celery_app import celery_app


class AttachmentProcessingRunner(Protocol):
    # 1. 输入：调用方传入的 self、processing_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 AttachmentProcessingRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, processing_job_id: UUID) -> None: ...


class AttachmentProcessingNotConfigured(RuntimeError):
    """The processing composition root is not enabled."""


class _FailClosedRunner:
    # 1. 输入：调用方传入的 self、processing_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 _FailClosedRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, processing_job_id: UUID) -> None:
        raise AttachmentProcessingNotConfigured(
            "Attachment processing is not configured; job remains durable for recovery"
        )


_runner: AttachmentProcessingRunner = _FailClosedRunner()


# 1. 输入：调用方传入的 runner。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def configure_attachment_processing_runner(runner: AttachmentProcessingRunner) -> None:
    global _runner
    _runner = runner


# 1. 输入：调用方传入的 processing_job_id。
# 2. 逻辑：处理一个受控的后台作业，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
@celery_app.task(
    name="worker.tasks.attachment_processing.process_attachment",
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
)  # type: ignore[untyped-decorator]
def process_attachment(processing_job_id: str) -> None:
    asyncio.run(_runner.run(processing_job_id=UUID(processing_job_id)))
