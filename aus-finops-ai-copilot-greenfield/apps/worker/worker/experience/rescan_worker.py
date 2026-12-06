"""Lease-bound runner for a privacy rescan with no raw Case access."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID, uuid4

from packages.schemas.experience import ClaimedExperienceRescanJob, ExperienceRescanAssessmentResult


class RescanRepository(Protocol):
    # 1. 输入：调用方传入的 self、rescan_job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 RescanRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedExperienceRescanJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def claim(
        self, *, rescan_job_id: UUID, worker_id: str, lease_token: UUID, now: datetime,
        lease_until: datetime,
    ) -> ClaimedExperienceRescanJob | None: ...

    # 1. 输入：调用方传入的 self、lease、now、lease_until。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 RescanRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedExperienceRescanJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def heartbeat(
        self, *, lease: ClaimedExperienceRescanJob, now: datetime, lease_until: datetime,
    ) -> ClaimedExperienceRescanJob | None: ...

    # 1. 输入：调用方传入的 self、lease、result、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 RescanRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete(
        self, *, lease: ClaimedExperienceRescanJob, result: ExperienceRescanAssessmentResult,
        now: datetime,
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、lease、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 RescanRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def fail(self, *, lease: ClaimedExperienceRescanJob, error_code: str, now: datetime) -> bool: ...


class PrivacyRescanProcessor(Protocol):
    """Receives only the durable version/policy reference, never raw source material."""

    # 1. 输入：调用方传入的 self、job、is_cancelled。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PrivacyRescanProcessor 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceRescanAssessmentResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def assess(
        self, *, job: ClaimedExperienceRescanJob, is_cancelled: Callable[[], bool]
    ) -> ExperienceRescanAssessmentResult: ...


@dataclass(frozen=True, slots=True)
class ExperienceRescanWorkerConfig:
    lease_duration: timedelta
    heartbeat_interval: timedelta

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ExperienceRescanWorkerConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if self.lease_duration <= timedelta() or self.heartbeat_interval <= timedelta():
            raise ValueError("rescan lease and heartbeat durations must be positive")
        if self.heartbeat_interval >= self.lease_duration:
            raise ValueError("rescan heartbeat must be shorter than its lease")


class ExperienceRescanWorker:
    """A loss of lease or processor failure leaves retrieval fail-closed through the job state."""

    # 1. 输入：调用方传入的 self、repository、processor、worker_id、config、clock。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ExperienceRescanWorker 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        repository: RescanRepository,
        processor: PrivacyRescanProcessor,
        worker_id: str,
        config: ExperienceRescanWorkerConfig,
        clock: Callable[[], datetime],
    ) -> None:
        if not worker_id.strip():
            raise ValueError("rescan worker_id is required")
        self._repository = repository
        self._processor = processor
        self._worker_id = worker_id
        self._config = config
        self._clock = clock

    # 1. 输入：调用方传入的 self、rescan_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 ExperienceRescanWorker 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, rescan_job_id: UUID) -> None:
        now = self._clock()
        lease = await self._repository.claim(
            rescan_job_id=rescan_job_id,
            worker_id=self._worker_id,
            lease_token=uuid4(),
            now=now,
            lease_until=now + self._config.lease_duration,
        )
        if lease is None:
            return
        state = _LeaseState(current=lease, lock=asyncio.Lock())
        finished = asyncio.Event()
        heartbeat = asyncio.create_task(self._heartbeat(state, finished))
        try:
            try:
                result = await self._processor.assess(job=lease, is_cancelled=lambda: state.lost)
            except Exception:
                if not state.lost:
                    await self._repository.fail(
                        lease=await state.snapshot(), error_code="privacy_rescan_processor_failed",
                        now=self._clock(),
                    )
                return
            if state.lost:
                return
            completed = await self._repository.complete(
                lease=await state.snapshot(), result=result, now=self._clock()
            )
            if not completed and not state.lost:
                await self._repository.fail(
                    lease=await state.snapshot(), error_code="privacy_rescan_completion_lost",
                    now=self._clock(),
                )
        finally:
            finished.set()
            heartbeat.cancel()
            try:
                await heartbeat
            except asyncio.CancelledError:
                pass

    # 1. 输入：调用方传入的 self、state、finished。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ExperienceRescanWorker 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _heartbeat(self, state: _LeaseState, finished: asyncio.Event) -> None:
        while not finished.is_set():
            await asyncio.sleep(self._config.heartbeat_interval.total_seconds())
            if finished.is_set():
                return
            current = await state.snapshot()
            renewed = await self._repository.heartbeat(
                lease=current,
                now=self._clock(),
                lease_until=self._clock() + self._config.lease_duration,
            )
            if renewed is None:
                state.lost = True
                return
            await state.replace(renewed)


@dataclass(slots=True)
class _LeaseState:
    current: ClaimedExperienceRescanJob
    lock: asyncio.Lock
    lost: bool = False

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _LeaseState 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedExperienceRescanJob；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def snapshot(self) -> ClaimedExperienceRescanJob:
        async with self.lock:
            return self.current

    # 1. 输入：调用方传入的 self、current。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _LeaseState 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def replace(self, current: ClaimedExperienceRescanJob) -> None:
        async with self.lock:
            self.current = current
