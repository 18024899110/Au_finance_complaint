"""Recovery loop for expired official-source synchronization leases."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


class OfficialSyncWatchdogRepository(Protocol):
    """Recovery is atomic with an Outbox event carrying the same sync job ID."""

    # 1. 输入：调用方传入的 self、now、batch_size。
    # 2. 逻辑：按范围列出目标记录，并遵守 OfficialSyncWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def list_expired_retryable(self, *, now: datetime, batch_size: int) -> tuple[UUID, ...]: ...

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def recover_expired(self, *, sync_job_id: UUID, worker_id: str, now: datetime) -> bool: ...


@dataclass(frozen=True, slots=True)
class OfficialSyncWatchdogResult:
    examined: int
    requeued: int


Clock = Callable[[], datetime]


class OfficialSyncWatchdog:
    # 1. 输入：调用方传入的 self、repository、worker_id、batch_size、clock。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncWatchdog 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        repository: OfficialSyncWatchdogRepository,
        worker_id: str,
        batch_size: int,
        clock: Clock,
    ) -> None:
        if not worker_id.strip():
            raise ValueError("official sync watchdog worker_id is required")
        if batch_size <= 0:
            raise ValueError("official sync watchdog batch_size must be positive")
        self._repository = repository
        self._worker_id = worker_id
        self._batch_size = batch_size
        self._clock = clock

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncWatchdog 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncWatchdogResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def scan_once(self) -> OfficialSyncWatchdogResult:
        now = self._clock()
        job_ids = await self._repository.list_expired_retryable(now=now, batch_size=self._batch_size)
        requeued = 0
        for sync_job_id in job_ids:
            if await self._repository.recover_expired(
                sync_job_id=sync_job_id, worker_id=self._worker_id, now=now
            ):
                requeued += 1
        return OfficialSyncWatchdogResult(examined=len(job_ids), requeued=requeued)
