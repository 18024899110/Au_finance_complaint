"""Bounded Watchdog orchestration for expired Run leases."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from apps.worker.worker.runtime.recovery_policy import RecoveryDecision, RecoveryPolicy
from packages.runtime.checkpoints import CheckpointSummary
from packages.runtime.watchdog import ExpiredRunLease


class WatchdogRepository(Protocol):
    # 1. 输入：调用方传入的 self、watchdog_id、now、recovery_lease_duration、batch_size。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 WatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Sequence[ExpiredRunLease]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def lease_expired_runs(
        self,
        *,
        watchdog_id: str,
        now: datetime,
        recovery_lease_duration: timedelta,
        batch_size: int,
    ) -> Sequence[ExpiredRunLease]: ...

    # 1. 输入：调用方传入的 self、run_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 WatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 CheckpointSummary | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def checkpoint_summary(self, *, run_id: UUID) -> CheckpointSummary | None: ...

    # 1. 输入：调用方传入的 self、candidate、watchdog_id、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 WatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def redispatch_same_run(
        self, *, candidate: ExpiredRunLease, watchdog_id: str, now: datetime
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、candidate、watchdog_id、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 WatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def cancel_after_crash(
        self, *, candidate: ExpiredRunLease, watchdog_id: str, now: datetime
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、candidate、watchdog_id、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 WatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def fail_unrecoverable(
        self, *, candidate: ExpiredRunLease, watchdog_id: str, now: datetime
    ) -> bool: ...


@dataclass(frozen=True, slots=True)
class WatchdogCycleResult:
    leased: int
    redispatched: int
    cancelled: int
    failed: int
    waiting: int


class RunWatchdog:
    """Creates a new Outbox delivery for the same Run, never a new attempt."""

    # 1. 输入：调用方传入的 self、repository、policy、watchdog_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 RunWatchdog 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self, *, repository: WatchdogRepository, policy: RecoveryPolicy, watchdog_id: str
    ) -> None:
        if not watchdog_id.strip():
            raise ValueError("watchdog_id is required")
        self._repository = repository
        self._policy = policy
        self._watchdog_id = watchdog_id

    # 1. 输入：调用方传入的 self、now、recovery_lease_duration、batch_size。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 RunWatchdog 所属的业务约束。
    # 3. 输出：返回签名约定的 WatchdogCycleResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run_once(
        self, *, now: datetime, recovery_lease_duration: timedelta, batch_size: int
    ) -> WatchdogCycleResult:
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        if recovery_lease_duration <= timedelta():
            raise ValueError("recovery_lease_duration must be positive")
        candidates = await self._repository.lease_expired_runs(
            watchdog_id=self._watchdog_id,
            now=now,
            recovery_lease_duration=recovery_lease_duration,
            batch_size=batch_size,
        )
        redispatched = 0
        cancelled = 0
        failed = 0
        waiting = 0
        for candidate in candidates:
            checkpoint = await self._repository.checkpoint_summary(run_id=candidate.run_id)
            decision = self._policy.decide(run=candidate.run, checkpoint=checkpoint, now=now)
            if decision is RecoveryDecision.REDISPATCH_SAME_RUN:
                redispatched += int(
                    await self._repository.redispatch_same_run(
                        candidate=candidate, watchdog_id=self._watchdog_id, now=now
                    )
                )
            elif decision is RecoveryDecision.CANCEL_SAFELY:
                cancelled += int(
                    await self._repository.cancel_after_crash(
                        candidate=candidate, watchdog_id=self._watchdog_id, now=now
                    )
                )
            elif decision is RecoveryDecision.FAIL_UNRECOVERABLE:
                failed += int(
                    await self._repository.fail_unrecoverable(
                        candidate=candidate, watchdog_id=self._watchdog_id, now=now
                    )
                )
            else:
                waiting += 1
        return WatchdogCycleResult(len(candidates), redispatched, cancelled, failed, waiting)
