"""Bounded, durable scheduling and crash recovery for historical-experience rescans."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


class RescanScheduleRepository(Protocol):
    # 1. 输入：调用方传入的 self、now、limit。
    # 2. 逻辑：投递已持久化的任务引用，并遵守 RescanScheduleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[object, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def dispatch_due(self, *, now: datetime, limit: int) -> tuple[object, ...]: ...

    # 1. 输入：调用方传入的 self、now、limit。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 RescanScheduleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[object, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def recover_expired(self, *, now: datetime, limit: int) -> tuple[object, ...]: ...


@dataclass(frozen=True, slots=True)
class ExperienceRescanSchedulerResult:
    dispatched: int
    recovered: int


class ExperienceRescanScheduler:
    # 1. 输入：调用方传入的 self、repository、batch_size、clock。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ExperienceRescanScheduler 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self, *, repository: RescanScheduleRepository, batch_size: int, clock: Callable[[], datetime]
    ) -> None:
        if batch_size <= 0:
            raise ValueError("rescan scheduler batch_size must be positive")
        self._repository = repository
        self._batch_size = batch_size
        self._clock = clock

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 ExperienceRescanScheduler 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceRescanSchedulerResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run_once(self) -> ExperienceRescanSchedulerResult:
        now = self._clock()
        recovered = await self._repository.recover_expired(now=now, limit=self._batch_size)
        dispatched = await self._repository.dispatch_due(now=now, limit=self._batch_size)
        return ExperienceRescanSchedulerResult(dispatched=len(dispatched), recovered=len(recovered))
