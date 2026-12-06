"""Lease-bound orchestration for approved official-policy synchronization.

The runner has no database, storage, or document-processing implementation.  It accepts only
trusted, narrow ports so the composition root can enforce source-version, receipt, and safe
ingestion transactions without ever giving the worker arbitrary URLs or object-storage keys.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol
from uuid import UUID, uuid4

from apps.api.app.schemas.runtime_configuration import RuntimeReliabilityConfig
from packages.policy_sources.contracts import (
    ApprovedOfficialSource,
    ConditionalFetchHeaders,
    OfficialFetchLimits,
    OfficialFetchResult,
    PolicySourceProvider,
)


class OfficialSyncProcessingOutcome(StrEnum):
    COMPLETED = "completed"
    RETRYABLE_FAILURE = "retryable_failure"
    TERMINAL_FAILURE = "terminal_failure"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class OfficialSyncLease:
    """A repository-issued lease; version changes after every successful heartbeat."""

    sync_job_id: UUID
    source_id: UUID
    source_config_version: str
    lease_owner: str
    lease_token: UUID
    lease_expires_at: datetime
    attempt_number: int
    version: int


@dataclass(frozen=True, slots=True)
class OfficialSyncProcessingResult:
    """Content-free result of platform safe processing and snapshot registration."""

    outcome: OfficialSyncProcessingOutcome
    error_code: str | None = None
    content_hash: str | None = None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncProcessingResult 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if self.outcome is OfficialSyncProcessingOutcome.COMPLETED:
            if self.error_code is not None or self.content_hash is None:
                raise ValueError("completed official sync processing requires only its content hash")
            return
        if self.outcome is OfficialSyncProcessingOutcome.CANCELLED:
            if self.error_code is not None or self.content_hash is not None:
                raise ValueError("cancelled official sync processing must not include a result")
            return
        if not self.error_code:
            raise ValueError("failed official sync processing requires a stable error code")
        if self.content_hash is not None:
            raise ValueError("failed official sync processing must not include a content hash")


@dataclass(frozen=True, slots=True)
class OfficialSyncRunnerConfig:
    """Approved values required to run one official source sync worker."""

    lease_duration: timedelta
    heartbeat_interval: timedelta
    max_transient_retries: int
    fetch_limits: OfficialFetchLimits

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRunnerConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if self.lease_duration <= timedelta() or self.heartbeat_interval <= timedelta():
            raise ValueError("official sync lease and heartbeat durations must be positive")
        if self.max_transient_retries < 0:
            raise ValueError("official sync transient retry budget must not be negative")

    # 1. 输入：调用方传入的 cls、reliability、fetch_limits。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRunnerConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncRunnerConfig；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    @classmethod
    def from_reliability(
        cls,
        reliability: RuntimeReliabilityConfig,
        *,
        fetch_limits: OfficialFetchLimits,
    ) -> OfficialSyncRunnerConfig:
        return cls(
            lease_duration=timedelta(seconds=reliability.run_lease_seconds),
            heartbeat_interval=timedelta(seconds=reliability.heartbeat_seconds),
            max_transient_retries=reliability.max_transient_retries,
            fetch_limits=fetch_limits,
        )


class OfficialSyncRepository(Protocol):
    """PostgreSQL-owned state transitions, each protected by lease owner/token/version CAS."""

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 OfficialSyncRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncLease | object | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def claim(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> OfficialSyncLease | object | None: ...

    # 1. 输入：调用方传入的 self、source_id、source_config_version。
    # 2. 逻辑：加载持久化或外部数据，并遵守 OfficialSyncRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ApprovedOfficialSource | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def load_approved_source(
        self, *, source_id: UUID, source_config_version: str
    ) -> ApprovedOfficialSource | None: ...

    # 1. 输入：调用方传入的 self、source_id、source_config_version。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ConditionalFetchHeaders；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def conditional_headers(
        self, *, source_id: UUID, source_config_version: str
    ) -> ConditionalFetchHeaders: ...

    # 1. 输入：调用方传入的 self、lease。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 OfficialSyncRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def is_cancel_requested(self, *, lease: OfficialSyncLease) -> bool: ...

    # 1. 输入：调用方传入的 self、lease、now、lease_until。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncLease | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def heartbeat(
        self, *, lease: OfficialSyncLease, now: datetime, lease_until: datetime
    ) -> OfficialSyncLease | None: ...

    # 1. 输入：调用方传入的 self、lease、fetched、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete_not_modified(
        self, *, lease: OfficialSyncLease, fetched: OfficialFetchResult, now: datetime
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、lease、fetched、processed、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete_processed(
        self,
        *,
        lease: OfficialSyncLease,
        fetched: OfficialFetchResult,
        processed: OfficialSyncProcessingResult,
        now: datetime,
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、lease、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def cancelled(self, *, lease: OfficialSyncLease, now: datetime) -> bool: ...

    # 1. 输入：调用方传入的 self、lease、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def retry_pending(self, *, lease: OfficialSyncLease, error_code: str, now: datetime) -> bool: ...

    # 1. 输入：调用方传入的 self、lease、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def fail(self, *, lease: OfficialSyncLease, error_code: str, now: datetime) -> bool: ...


class OfficialSyncIngestion(Protocol):
    """Processes only opaque quarantine references through the platform Plan 03 pipeline."""

    # 1. 输入：调用方传入的 self、lease、source、fetched、is_cancelled。
    # 2. 逻辑：处理一个受控的后台作业，并遵守 OfficialSyncIngestion 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncProcessingResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def process_fetched(
        self,
        *,
        lease: OfficialSyncLease,
        source: ApprovedOfficialSource,
        fetched: OfficialFetchResult,
        is_cancelled: Callable[[], Awaitable[bool]],
    ) -> OfficialSyncProcessingResult: ...

    # 1. 输入：调用方传入的 self、fetched。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncIngestion 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_fetched(self, *, fetched: OfficialFetchResult) -> None: ...


Clock = Callable[[], datetime]


@dataclass(slots=True)
class _LeaseState:
    current: OfficialSyncLease
    lock: asyncio.Lock
    lost: bool = False

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _LeaseState 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncLease；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def snapshot(self) -> OfficialSyncLease:
        async with self.lock:
            return self.current

    # 1. 输入：调用方传入的 self、value。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _LeaseState 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def replace(self, value: OfficialSyncLease) -> None:
        async with self.lock:
            self.current = value

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 _LeaseState 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def mark_lost(self) -> None:
        async with self.lock:
            self.lost = True

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 _LeaseState 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def is_lost(self) -> bool:
        async with self.lock:
            return self.lost


class OfficialSyncRunner:
    # 1. 输入：调用方传入的 self、repository、provider、ingestion、worker_id、config、clock。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        repository: OfficialSyncRepository,
        provider: PolicySourceProvider,
        ingestion: OfficialSyncIngestion,
        worker_id: str,
        config: OfficialSyncRunnerConfig,
        clock: Clock,
    ) -> None:
        if not worker_id.strip():
            raise ValueError("official sync worker_id is required")
        self._repository = repository
        self._provider = provider
        self._ingestion = ingestion
        self._worker_id = worker_id
        self._config = config
        self._clock = clock

    # 1. 输入：调用方传入的 self、sync_job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 OfficialSyncRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, sync_job_id: UUID) -> None:
        now = self._clock()
        claimed = await self._repository.claim(
            sync_job_id=sync_job_id,
            worker_id=self._worker_id,
            lease_token=uuid4(),
            now=now,
            lease_until=now + self._config.lease_duration,
        )
        if not isinstance(claimed, OfficialSyncLease):
            return

        lease = _LeaseState(current=claimed, lock=asyncio.Lock())
        finished = asyncio.Event()
        heartbeat = asyncio.create_task(self._heartbeat(lease, finished))
        fetched: OfficialFetchResult | None = None
        try:
            source = await self._repository.load_approved_source(
                source_id=claimed.source_id,
                source_config_version=claimed.source_config_version,
            )
            if source is None:
                await self._fail(lease, "official_source_not_approved")
                return
            if await self._is_cancelled(lease):
                await self._cancel(lease)
                return

            try:
                fetched = await self._provider.fetch(
                    approved_source=source,
                    conditional=await self._repository.conditional_headers(
                        source_id=claimed.source_id,
                        source_config_version=claimed.source_config_version,
                    ),
                    limits=self._config.fetch_limits,
                )
            except Exception:
                await self._retry_or_fail(lease, "official_sync_fetch_failed")
                return

            if await self._is_cancelled(lease):
                await self._discard(fetched)
                await self._cancel(lease)
                return
            if await lease.is_lost():
                await self._discard(fetched)
                return
            if await self._repository.load_approved_source(
                source_id=claimed.source_id,
                source_config_version=claimed.source_config_version,
            ) is None:
                await self._discard(fetched)
                await self._fail(lease, "official_source_configuration_stale")
                return

            if fetched.not_modified:
                await self._repository.complete_not_modified(
                    lease=await lease.snapshot(), fetched=fetched, now=self._clock()
                )
                return

            try:
                result = await self._ingestion.process_fetched(
                    lease=await lease.snapshot(),
                    source=source,
                    fetched=fetched,
                    is_cancelled=lambda: self._is_cancelled(lease),
                )
            except Exception:
                await self._discard(fetched)
                await self._retry_or_fail(lease, "official_sync_processing_failed")
                return

            if await lease.is_lost():
                return
            if result.outcome is OfficialSyncProcessingOutcome.COMPLETED:
                await self._repository.complete_processed(
                    lease=await lease.snapshot(), fetched=fetched, processed=result, now=self._clock()
                )
            elif result.outcome is OfficialSyncProcessingOutcome.CANCELLED:
                await self._cancel(lease)
            elif result.outcome is OfficialSyncProcessingOutcome.RETRYABLE_FAILURE:
                await self._retry_or_fail(lease, result.error_code or "official_sync_processing_failed")
            else:
                await self._fail(lease, result.error_code or "official_sync_processing_failed")
        finally:
            finished.set()
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat

    # 1. 输入：调用方传入的 self、lease。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 OfficialSyncRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _is_cancelled(self, lease: _LeaseState) -> bool:
        if await lease.is_lost():
            return True
        return await self._repository.is_cancel_requested(lease=await lease.snapshot())

    # 1. 输入：调用方传入的 self、lease。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _cancel(self, lease: _LeaseState) -> None:
        if not await lease.is_lost():
            await self._repository.cancelled(lease=await lease.snapshot(), now=self._clock())

    # 1. 输入：调用方传入的 self、lease、error_code。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _fail(self, lease: _LeaseState, error_code: str) -> None:
        if not await lease.is_lost():
            await self._repository.fail(lease=await lease.snapshot(), error_code=error_code, now=self._clock())

    # 1. 输入：调用方传入的 self、lease、error_code。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _retry_or_fail(self, lease: _LeaseState, error_code: str) -> None:
        current = await lease.snapshot()
        if await lease.is_lost():
            return
        if current.attempt_number > self._config.max_transient_retries:
            await self._repository.fail(
                lease=current, error_code="official_sync_retry_budget_exhausted", now=self._clock()
            )
            return
        await self._repository.retry_pending(lease=current, error_code=error_code, now=self._clock())

    # 1. 输入：调用方传入的 self、fetched。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _discard(self, fetched: OfficialFetchResult) -> None:
        if fetched.body_stream_ref is not None:
            await self._ingestion.discard_fetched(fetched=fetched)

    # 1. 输入：调用方传入的 self、lease、finished。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _heartbeat(self, lease: _LeaseState, finished: asyncio.Event) -> None:
        while not finished.is_set():
            await asyncio.sleep(self._config.heartbeat_interval.total_seconds())
            if finished.is_set():
                return
            current = await lease.snapshot()
            updated = await self._repository.heartbeat(
                lease=current,
                now=self._clock(),
                lease_until=self._clock() + self._config.lease_duration,
            )
            if updated is None:
                await lease.mark_lost()
                return
            await lease.replace(updated)
