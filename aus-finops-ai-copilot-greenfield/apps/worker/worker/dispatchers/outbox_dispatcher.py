"""Transactional Outbox delivery adapter.

The API domain transaction is responsible for creating Outbox events. This module only leases
already-committed references, publishes their minimal queue payload, then asks the domain port to
record the delivery outcome with a lease-owner/version compare-and-swap.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal, Protocol
from uuid import UUID

from apps.worker.worker.runtime_config import OutboxDispatcherConfig
from packages.runtime.outbox import LeasedOutboxEvent


@dataclass(frozen=True, slots=True)
class DispatchRoute:
    task_name: str
    queue_name: str
    payload_key: str


DISPATCH_ROUTES: Final[Mapping[str, DispatchRoute]] = {
    "agent.run.requested": DispatchRoute(
        task_name="worker.tasks.agent.execute_run",
        queue_name="agent_interactive",
        payload_key="run_id",
    ),
    "agent.run.resumed": DispatchRoute(
        task_name="worker.tasks.agent.execute_run",
        queue_name="agent_interactive",
        payload_key="run_id",
    ),
    "attachment.processing.requested": DispatchRoute(
        task_name="worker.tasks.attachment_processing.process_attachment",
        queue_name="attachment_processing",
        payload_key="processing_job_id",
    ),
    "attachment.processing.retry.requested": DispatchRoute(
        task_name="worker.tasks.attachment_processing.process_attachment",
        queue_name="attachment_processing",
        payload_key="processing_job_id",
    ),
    "search.index.requested": DispatchRoute(
        task_name="milvus_worker.tasks.process_index_job",
        queue_name="milvus_indexing",
        payload_key="job_id",
    ),
    "experience.rescan.requested": DispatchRoute(
        task_name="worker.tasks.experience_rescan.process_rescan",
        queue_name="experience_rescan",
        payload_key="rescan_job_id",
    ),
    "official.source.sync.requested": DispatchRoute(
        task_name="worker.tasks.official_policy_sync.sync_source",
        queue_name="official_policy_sync",
        payload_key="sync_job_id",
    ),
    "draft.export.requested": DispatchRoute(
        task_name="worker.tasks.export.render_export",
        queue_name="export_render",
        payload_key="export_job_id",
    ),
    "draft.export.retry.requested": DispatchRoute(
        task_name="worker.tasks.export.render_export",
        queue_name="export_render",
        payload_key="export_job_id",
    ),
}


class OutboxDispatchPort(Protocol):
    """Domain-owned Outbox lifecycle operations.

    ``lease_batch`` performs its own ``FOR UPDATE SKIP LOCKED`` query and tenant-fair ordering.
    It returns events only after a successful lease transition. The Worker never performs an
    unscoped Outbox query or chooses a tenant.
    """

    # 1. 输入：调用方传入的 self、dispatcher_id、now、lease_until、batch_size。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 Sequence[LeasedOutboxEvent]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def lease_batch(
        self,
        *,
        dispatcher_id: str,
        now: datetime,
        lease_until: datetime,
        batch_size: int,
    ) -> Sequence[LeasedOutboxEvent]: ...

    # 1. 输入：调用方传入的 self、outbox_event_id、dispatcher_id、expected_version、now。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 OutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def mark_dispatched(
        self,
        *,
        outbox_event_id: UUID,
        dispatcher_id: str,
        expected_version: int,
        now: datetime,
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、outbox_event_id、dispatcher_id、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def reschedule(
        self,
        *,
        outbox_event_id: UUID,
        dispatcher_id: str,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool: ...

    # 1. 输入：调用方传入的 self、outbox_event_id、dispatcher_id、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def dead_letter(
        self,
        *,
        outbox_event_id: UUID,
        dispatcher_id: str,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool: ...


class TaskPublisher(Protocol):
    """A queue publisher that accepts only a task name, minimal kwargs and route."""

    # 1. 输入：调用方传入的 self、task_name、kwargs、queue_name、task_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 TaskPublisher 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def send_task(
        self,
        *,
        task_name: str,
        kwargs: Mapping[str, str],
        queue_name: str,
        task_id: str,
    ) -> None: ...


class SyncTaskSender(Protocol):
    """The small synchronous subset of the Celery application used by this adapter."""

    # 1. 输入：调用方传入的 self、task_name、kwargs、queue、task_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 SyncTaskSender 所属的业务约束。
    # 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def send_task(
        self,
        task_name: str,
        *,
        kwargs: Mapping[str, str],
        queue: str,
        task_id: str,
    ) -> object: ...


class CeleryTaskPublisher:
    """Publish through Celery without reading or interpreting any business data."""

    # 1. 输入：调用方传入的 self、sender。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 CeleryTaskPublisher 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, sender: SyncTaskSender) -> None:
        self._sender = sender

    # 1. 输入：调用方传入的 self、task_name、kwargs、queue_name、task_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 CeleryTaskPublisher 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def send_task(
        self,
        *,
        task_name: str,
        kwargs: Mapping[str, str],
        queue_name: str,
        task_id: str,
    ) -> None:
        self._sender.send_task(
            task_name,
            kwargs=kwargs,
            queue=queue_name,
            task_id=task_id,
        )


class DispatchSendError(Exception):
    """A normalized broker outcome that never includes broker response text."""

    # 1. 输入：调用方传入的 self、error_code、retryable。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 DispatchSendError 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, error_code: str, *, retryable: bool) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class DispatchCycleResult:
    leased: int
    dispatched: int
    rescheduled: int
    dead_lettered: int
    lease_lost_after_send: int


Clock = Callable[[], datetime]
DispatchOutcome = Literal["dispatched", "rescheduled", "dead_lettered", "lease_lost_after_send"]


class OutboxDispatcher:
    """Runs one bounded, at-least-once dispatch cycle.

    A crash after ``send_task`` and before ``mark_dispatched`` intentionally leaves the lease to
    expire. A later cycle can redeliver the stable business reference safely.
    """

    # 1. 输入：调用方传入的 self、outbox、publisher、dispatcher_id、config、clock。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OutboxDispatcher 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        outbox: OutboxDispatchPort,
        publisher: TaskPublisher,
        dispatcher_id: str,
        config: OutboxDispatcherConfig,
        clock: Clock = lambda: datetime.now(UTC),
    ) -> None:
        if not dispatcher_id.strip():
            raise ValueError("dispatcher_id is required")
        self._outbox = outbox
        self._publisher = publisher
        self._dispatcher_id = dispatcher_id
        self._config = config
        self._clock = clock

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：投递已持久化的任务引用，并遵守 OutboxDispatcher 所属的业务约束。
    # 3. 输出：返回签名约定的 DispatchCycleResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def dispatch_once(self) -> DispatchCycleResult:
        now = self._clock()
        events = await self._outbox.lease_batch(
            dispatcher_id=self._dispatcher_id,
            now=now,
            lease_until=now + self._config.lease_duration,
            batch_size=self._config.batch_size,
        )
        dispatched = 0
        rescheduled = 0
        dead_lettered = 0
        lease_lost_after_send = 0

        for event in events:
            outcome = await self._dispatch_event(event)
            if outcome == "dispatched":
                dispatched += 1
            elif outcome == "rescheduled":
                rescheduled += 1
            elif outcome == "dead_lettered":
                dead_lettered += 1
            else:
                lease_lost_after_send += 1

        return DispatchCycleResult(
            leased=len(events),
            dispatched=dispatched,
            rescheduled=rescheduled,
            dead_lettered=dead_lettered,
            lease_lost_after_send=lease_lost_after_send,
        )

    # 1. 输入：调用方传入的 self、event。
    # 2. 逻辑：投递已持久化的任务引用，并遵守 OutboxDispatcher 所属的业务约束。
    # 3. 输出：返回签名约定的 DispatchOutcome；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _dispatch_event(self, event: LeasedOutboxEvent) -> DispatchOutcome:
        route = DISPATCH_ROUTES.get(event.event_type)
        if route is None:
            await self._dead_letter(event, "unknown_outbox_route")
            return "dead_lettered"
        if not _is_valid_route_reference(event, route):
            await self._dead_letter(event, "invalid_outbox_reference")
            return "dead_lettered"

        try:
            await self._publisher.send_task(
                task_name=route.task_name,
                kwargs={route.payload_key: str(event.reference_id)},
                queue_name=route.queue_name,
                task_id=str(event.outbox_event_id),
            )
        except DispatchSendError as error:
            if error.retryable:
                await self._reschedule(event, error.error_code)
                return "rescheduled"
            await self._dead_letter(event, error.error_code)
            return "dead_lettered"
        except Exception:
            await self._reschedule(event, "broker_send_failed")
            return "rescheduled"

        marked = await self._outbox.mark_dispatched(
            outbox_event_id=event.outbox_event_id,
            dispatcher_id=self._dispatcher_id,
            expected_version=event.version,
            now=self._clock(),
        )
        return "dispatched" if marked else "lease_lost_after_send"

    # 1. 输入：调用方传入的 self、event、error_code。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OutboxDispatcher 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _reschedule(self, event: LeasedOutboxEvent, error_code: str) -> None:
        await self._outbox.reschedule(
            outbox_event_id=event.outbox_event_id,
            dispatcher_id=self._dispatcher_id,
            expected_version=event.version,
            error_code=error_code,
            now=self._clock(),
        )

    # 1. 输入：调用方传入的 self、event、error_code。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OutboxDispatcher 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _dead_letter(self, event: LeasedOutboxEvent, error_code: str) -> None:
        await self._outbox.dead_letter(
            outbox_event_id=event.outbox_event_id,
            dispatcher_id=self._dispatcher_id,
            expected_version=event.version,
            error_code=error_code,
            now=self._clock(),
        )


# 1. 输入：调用方传入的 event、route。
# 2. 逻辑：判断目标是否满足状态条件，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _is_valid_route_reference(event: LeasedOutboxEvent, route: DispatchRoute) -> bool:
    expected_reference_type = {
        "run_id": "agent_run",
        "processing_job_id": "attachment_processing_job",
        "job_id": "search_index_job",
        "rescan_job_id": "experience_rescan_job",
        "sync_job_id": "official_source_sync_job",
        "export_job_id": "export_job",
    }.get(route.payload_key)
    return expected_reference_type == event.reference_type


# 1. 输入：调用方传入的 dispatcher、wait_for_next_cycle、is_stopping。
# 2. 逻辑：运行一个受控的工作单元，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def run_dispatch_loop(
    dispatcher: OutboxDispatcher,
    *,
    wait_for_next_cycle: Callable[[], Awaitable[None]],
    is_stopping: Callable[[], bool],
) -> None:
    """Run bounded cycles; cadence belongs to approved runtime configuration."""
    while not is_stopping():
        await dispatcher.dispatch_once()
        await wait_for_next_cycle()
