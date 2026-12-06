"""Lease-bound attachment processing lifecycle.

The actual safety and parsing stages are supplied by a later composition root. This module owns
only delivery recovery semantics and therefore cannot mark a job successful without a processor.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from packages.schemas.attachment_types import ClaimedProcessingJob


class ProcessingOutcome(StrEnum):
    COMPLETED = "completed"
    RETRYABLE_FAILURE = "retryable_failure"
    TERMINAL_FAILURE = "terminal_failure"
    CANCELLED = "cancelled"


class ProcessingJobErrorCode(StrEnum):
    INVALID_PROCESSING_OUTCOME = "invalid_processing_outcome"
    PROCESSING_UNHANDLED_EXCEPTION = "processing_unhandled_exception"


class ProcessingJobRepository(Protocol):
    # 1. 输入：调用方传入的 self、processing_job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedProcessingJob | object | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def claim(
        self,
        *,
        processing_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedProcessingJob | object | None: ...

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、now、lease_until。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedProcessingJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def heartbeat(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedProcessingJob | None: ...

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def is_cancel_requested(
        self, *, processing_job_id: UUID, lease_owner: str, lease_token: UUID, expected_version: int
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def cancelled(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def retry_pending(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def fail(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool: ...


class ProcessingStageProcessor(Protocol):
    # 1. 输入：调用方传入的 self、job、is_cancelled。
    # 2. 逻辑：处理一个受控的后台作业，并遵守 ProcessingStageProcessor 所属的业务约束。
    # 3. 输出：返回签名约定的 ProcessingOutcome | str；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def process(
        self, job: ClaimedProcessingJob, *, is_cancelled: Callable[[], Awaitable[bool]]
    ) -> ProcessingOutcome | str: ...


Clock = Callable[[], datetime]


@dataclass(slots=True)
class _LeaseState:
    current: ClaimedProcessingJob
    lock: asyncio.Lock

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _LeaseState 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedProcessingJob；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def snapshot(self) -> ClaimedProcessingJob:
        async with self.lock:
            return self.current

    # 1. 输入：调用方传入的 self、updated。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _LeaseState 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def replace(self, updated: ClaimedProcessingJob) -> None:
        async with self.lock:
            self.current = updated


class ProcessingJobRunner:
    # 1. 输入：调用方传入的 self、repository、processor、worker_id、lease_duration、heartbeat_interval、clock。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ProcessingJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        repository: ProcessingJobRepository,
        processor: ProcessingStageProcessor,
        worker_id: str,
        lease_duration: timedelta,
        heartbeat_interval: timedelta,
        clock: Clock,
    ) -> None:
        if not worker_id.strip():
            raise ValueError("worker_id is required")
        if lease_duration <= timedelta() or heartbeat_interval <= timedelta():
            raise ValueError("lease and heartbeat durations must be positive")
        self._repository = repository
        self._processor = processor
        self._worker_id = worker_id
        self._lease_duration = lease_duration
        self._heartbeat_interval = heartbeat_interval
        self._clock = clock

    # 1. 输入：调用方传入的 self、processing_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 ProcessingJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, processing_job_id: UUID) -> None:
        from uuid import uuid4

        now = self._clock()
        claimed = await self._repository.claim(
            processing_job_id=processing_job_id,
            worker_id=self._worker_id,
            lease_token=uuid4(),
            now=now,
            lease_until=now + self._lease_duration,
        )
        if not isinstance(claimed, ClaimedProcessingJob):
            return

        finished = asyncio.Event()
        lease = _LeaseState(current=claimed, lock=asyncio.Lock())
        heartbeat_task = asyncio.create_task(self._heartbeat(lease, finished))
        try:
            try:
                outcome = await self._processor.process(
                    claimed,
                    is_cancelled=lambda: self._is_cancelled(lease),
                )
            except Exception:
                outcome = ProcessingJobErrorCode.PROCESSING_UNHANDLED_EXCEPTION
        finally:
            finished.set()
            heartbeat_task.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat_task

        current = await lease.snapshot()
        if outcome == ProcessingOutcome.COMPLETED or outcome == ProcessingOutcome.COMPLETED.value:
            await self._repository.complete(
                processing_job_id=current.processing_job_id,
                lease_owner=current.lease_owner,
                lease_token=current.lease_token,
                expected_version=current.version,
                now=self._clock(),
            )
        elif outcome == ProcessingOutcome.CANCELLED or outcome == ProcessingOutcome.CANCELLED.value:
            await self._repository.cancelled(
                processing_job_id=current.processing_job_id,
                lease_owner=current.lease_owner,
                lease_token=current.lease_token,
                expected_version=current.version,
                now=self._clock(),
            )
        elif outcome == ProcessingOutcome.RETRYABLE_FAILURE or outcome == ProcessingOutcome.RETRYABLE_FAILURE.value:
            await self._repository.retry_pending(
                processing_job_id=current.processing_job_id,
                lease_owner=current.lease_owner,
                lease_token=current.lease_token,
                expected_version=current.version,
                error_code="processing_retryable_failure",
                now=self._clock(),
            )
        elif outcome == ProcessingOutcome.TERMINAL_FAILURE or outcome == ProcessingOutcome.TERMINAL_FAILURE.value:
            await self._repository.fail(
                processing_job_id=current.processing_job_id,
                lease_owner=current.lease_owner,
                lease_token=current.lease_token,
                expected_version=current.version,
                error_code="processing_terminal_failure",
                now=self._clock(),
            )
        else:
            error_code = (
                outcome.value
                if isinstance(outcome, ProcessingJobErrorCode)
                else ProcessingJobErrorCode.INVALID_PROCESSING_OUTCOME.value
            )
            await self._repository.fail(
                processing_job_id=current.processing_job_id,
                lease_owner=current.lease_owner,
                lease_token=current.lease_token,
                expected_version=current.version,
                error_code=error_code,
                now=self._clock(),
            )

    # 1. 输入：调用方传入的 self、lease。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 ProcessingJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _is_cancelled(self, lease: _LeaseState) -> bool:
        current = await lease.snapshot()
        return await self._repository.is_cancel_requested(
            processing_job_id=current.processing_job_id,
            lease_owner=current.lease_owner,
            lease_token=current.lease_token,
            expected_version=current.version,
        )

    # 1. 输入：调用方传入的 self、lease、finished。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ProcessingJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _heartbeat(self, lease: _LeaseState, finished: asyncio.Event) -> None:
        while not finished.is_set():
            await asyncio.sleep(self._heartbeat_interval.total_seconds())
            if finished.is_set():
                return
            current = await lease.snapshot()
            updated = await self._repository.heartbeat(
                processing_job_id=current.processing_job_id,
                lease_owner=current.lease_owner,
                lease_token=current.lease_token,
                expected_version=current.version,
                now=self._clock(),
                lease_until=self._clock() + self._lease_duration,
            )
            if updated is None:
                return
            await lease.replace(updated)
