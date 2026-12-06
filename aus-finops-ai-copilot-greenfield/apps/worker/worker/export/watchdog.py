"""Recover expired export leases without treating Celery as business truth."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


class ExportWatchdogRepository(Protocol):
    # 1. 输入：调用方传入的 self、now、batch_size。
    # 2. 逻辑：按范围列出目标记录，并遵守 ExportWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def list_expired(self, *, now: datetime, batch_size: int) -> tuple[UUID, ...]: ...

    # 1. 输入：调用方传入的 self、export_job_id、watchdog_id、now、max_attempts。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ExportWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def recover_expired(
        self, *, export_job_id: UUID, watchdog_id: str, now: datetime, max_attempts: int
    ) -> bool: ...


@dataclass(frozen=True, slots=True)
class ExportWatchdogResult:
    examined: int
    recovered: int


class ExportWatchdog:
    # 1. 输入：调用方传入的 self、repository、watchdog_id、batch_size、max_attempts、clock。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ExportWatchdog 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        repository: ExportWatchdogRepository,
        watchdog_id: str,
        batch_size: int,
        max_attempts: int,
        clock: Callable[[], datetime],
    ) -> None:
        if not watchdog_id.strip():
            raise ValueError("watchdog_id is required")
        if batch_size <= 0 or max_attempts <= 0:
            raise ValueError("batch_size and max_attempts must be positive")
        self._repository = repository
        self._watchdog_id = watchdog_id
        self._batch_size = batch_size
        self._max_attempts = max_attempts
        self._clock = clock

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ExportWatchdog 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportWatchdogResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def scan_once(self) -> ExportWatchdogResult:
        now = self._clock()
        job_ids = await self._repository.list_expired(now=now, batch_size=self._batch_size)
        recovered = 0
        for export_job_id in job_ids:
            recovered += int(
                await self._repository.recover_expired(
                    export_job_id=export_job_id,
                    watchdog_id=self._watchdog_id,
                    now=now,
                    max_attempts=self._max_attempts,
                )
            )
        return ExportWatchdogResult(examined=len(job_ids), recovered=recovered)
