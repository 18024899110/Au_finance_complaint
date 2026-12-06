"""Worker contracts for owner/version-bound Run leases and heartbeats."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

from apps.api.app.services.run_lifecycle_service import ClaimedRun, LeaseLostError


class RunLeasePort(Protocol):
    # 1. 输入：调用方传入的 self、claimed_run、now、lease_duration。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 RunLeasePort 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedRun；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def heartbeat(
        self, *, claimed_run: ClaimedRun, now: datetime, lease_duration: timedelta
    ) -> ClaimedRun: ...


Clock = Callable[[], datetime]


# 1. 输入：调用方传入的 lease_service、claimed_run、lease_duration、heartbeat_interval、clock、is_finished。
# 2. 逻辑：运行一个受控的工作单元，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ClaimedRun；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def run_heartbeat_loop(
    *,
    lease_service: RunLeasePort,
    claimed_run: ClaimedRun,
    lease_duration: timedelta,
    heartbeat_interval: timedelta,
    clock: Clock,
    is_finished: Callable[[], bool],
) -> ClaimedRun:
    """Extend a lease until execution ends or ownership is lost.

    Intervals are supplied by an approved runtime configuration; no timing default is embedded in
    the Worker.  A failed heartbeat propagates ``LeaseLostError`` so the graph stops at its next
    safe boundary.
    """
    if heartbeat_interval <= timedelta():
        raise ValueError("heartbeat_interval must be positive")
    current = claimed_run
    while not is_finished():
        await asyncio.sleep(heartbeat_interval.total_seconds())
        if is_finished():
            break
        try:
            current = await lease_service.heartbeat(
                claimed_run=current, now=clock(), lease_duration=lease_duration
            )
        except LeaseLostError:
            raise
    return current
