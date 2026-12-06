"""Trusted composition of a delivered Run with its database-backed runtime services."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.app.services.run_lifecycle_service import (
    ClaimedRun,
    ClaimRejected,
    LeaseLostError,
    RunLeaseService,
    RunLifecycleService,
)
from apps.worker.worker.runtime.checkpointer import (
    ApprovedCheckpointerDependency,
    CheckpointerUnavailableError,
    PostgresCheckpointerConfig,
    PostgresCheckpointerFactory,
)

AGENT_GRAPH_NOT_ENABLED: Final = "agent_graph_not_enabled"
CHECKPOINTER_UNAVAILABLE: Final = "checkpointer_unavailable"
INVALID_CHECKPOINT_THREAD: Final = "invalid_checkpoint_thread"
AGENT_EXECUTION_FAILED: Final = "agent_execution_failed"


class GraphExecutionStatus(StrEnum):
    """Terminal or safe-boundary outcomes returned by an enabled graph runtime."""

    COMPLETED = "completed"
    AWAITING_HUMAN = "awaiting_human"


@dataclass(frozen=True, slots=True)
class GraphExecutionResult:
    """Outcome plus the lease-refreshed projection the executor must finalize."""

    status: GraphExecutionStatus
    claimed_run: ClaimedRun


class GraphRuntimeNotEnabled(RuntimeError):
    """Plan 05 has not yet installed the six-Agent graph implementation."""


class GraphExecutionPort(Protocol):
    # 1. 输入：调用方传入的 self、claimed_run、thread_id、checkpointer。
    # 2. 逻辑：执行受控的后台工作，并遵守 GraphExecutionPort 所属的业务约束。
    # 3. 输出：返回签名约定的 GraphExecutionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def execute(
        self,
        *,
        claimed_run: ClaimedRun,
        thread_id: str,
        checkpointer: object,
    ) -> GraphExecutionResult: ...


class CheckpointerFactoryPort(Protocol):
    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 CheckpointerFactoryPort 所属的业务约束。
    # 3. 输出：返回签名约定的 AbstractAsyncContextManager[object]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def open(self) -> AbstractAsyncContextManager[object]: ...


class RunLeasePort(Protocol):
    # 1. 输入：调用方传入的 self、run_id、worker_id、now、lease_duration。
    # 2. 逻辑：原子申领待处理工作，并遵守 RunLeasePort 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedRun | ClaimRejected；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def claim(
        self, *, run_id: UUID, worker_id: str, now: datetime, lease_duration: timedelta
    ) -> ClaimedRun | ClaimRejected: ...


class RunLifecyclePort(Protocol):
    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 RunLifecyclePort 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedRun；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def mark_running(self, *, claimed_run: ClaimedRun) -> ClaimedRun: ...

    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 RunLifecyclePort 所属的业务约束。
    # 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete(self, *, claimed_run: ClaimedRun) -> object: ...

    # 1. 输入：调用方传入的 self、claimed_run、error_code。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 RunLifecyclePort 所属的业务约束。
    # 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def fail(self, *, claimed_run: ClaimedRun, error_code: str) -> object: ...


LeaseFactory = Callable[[AsyncSession], RunLeasePort]
LifecycleFactory = Callable[[AsyncSession], RunLifecyclePort]
Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class RunExecutorConfig:
    """Approved runtime inputs supplied only by the Worker composition root."""

    lease_duration: timedelta

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 RunExecutorConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if self.lease_duration <= timedelta():
            raise ValueError("lease_duration must be positive")


class GraphRuntimeNotEnabledAdapter:
    """Fail closed until Plan 05 provides the verified six-Agent graph."""

    # 1. 输入：调用方传入的 self、claimed_run、thread_id、checkpointer。
    # 2. 逻辑：执行受控的后台工作，并遵守 GraphRuntimeNotEnabledAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 GraphExecutionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def execute(
        self,
        *,
        claimed_run: ClaimedRun,
        thread_id: str,
        checkpointer: object,
    ) -> GraphExecutionResult:
        raise GraphRuntimeNotEnabled(
            "The Agent graph is not enabled; this Run must not invoke a legacy workflow"
        )


class PostgresRunExecutor:
    """Execute one durable Run using only the identity delivered by Celery.

    Tenant, Case, Conversation and Turn scope are loaded as part of the PostgreSQL lease claim.
    The graph receives the trusted ``ClaimedRun`` projection rather than any task payload.
    """

    # 1. 输入：调用方传入的 self、session_factory、config、checkpointer_factory、graph、clock、lease_factory、lifecycle_factory。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresRunExecutor 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        config: RunExecutorConfig,
        checkpointer_factory: CheckpointerFactoryPort,
        graph: GraphExecutionPort,
        clock: Clock,
        lease_factory: LeaseFactory = RunLeaseService,
        lifecycle_factory: LifecycleFactory = RunLifecycleService,
    ) -> None:
        self._sessions = session_factory
        self._config = config
        self._checkpointer_factory = checkpointer_factory
        self._graph = graph
        self._clock = clock
        self._lease_factory = lease_factory
        self._lifecycle_factory = lifecycle_factory

    # 1. 输入：调用方传入的 self、run_id、worker_id。
    # 2. 逻辑：执行受控的后台工作，并遵守 PostgresRunExecutor 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def execute(self, *, run_id: UUID, worker_id: str) -> None:
        claimed_run = await self._claim(run_id=run_id, worker_id=worker_id)
        if isinstance(claimed_run, ClaimRejected):
            return

        running = await self._mark_running(claimed_run=claimed_run)
        if running.checkpoint_thread_id != str(run_id):
            await self._fail(claimed_run=running, error_code=INVALID_CHECKPOINT_THREAD)
            return

        try:
            async with self._checkpointer_factory.open() as checkpointer:
                result = await self._graph.execute(
                    claimed_run=running,
                    thread_id=running.checkpoint_thread_id,
                    checkpointer=checkpointer,
                )
        except GraphRuntimeNotEnabled:
            await self._fail(claimed_run=running, error_code=AGENT_GRAPH_NOT_ENABLED)
            return
        except CheckpointerUnavailableError:
            await self._fail(claimed_run=running, error_code=CHECKPOINTER_UNAVAILABLE)
            return
        except LeaseLostError:
            return
        except Exception:
            await self._fail(claimed_run=running, error_code=AGENT_EXECUTION_FAILED)
            return

        if result.status is GraphExecutionStatus.AWAITING_HUMAN:
            # The interrupting node committed the review task and moved the Run to
            # AWAITING_HUMAN. The Worker releases the Run here; the Turn lock is retained
            # so a later resume continues on the same checkpoint thread.
            return
        await self._complete(claimed_run=result.claimed_run)

    # 1. 输入：调用方传入的 self、run_id、worker_id。
    # 2. 逻辑：原子申领待处理工作，并遵守 PostgresRunExecutor 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedRun | ClaimRejected；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _claim(self, *, run_id: UUID, worker_id: str) -> ClaimedRun | ClaimRejected:
        async with self._sessions() as session:
            return await self._lease_factory(session).claim(
                run_id=run_id,
                worker_id=worker_id,
                now=self._clock(),
                lease_duration=self._config.lease_duration,
            )

    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 PostgresRunExecutor 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedRun；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _mark_running(self, *, claimed_run: ClaimedRun) -> ClaimedRun:
        async with self._sessions() as session:
            return await self._lifecycle_factory(session).mark_running(claimed_run=claimed_run)

    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresRunExecutor 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _complete(self, *, claimed_run: ClaimedRun) -> None:
        async with self._sessions() as session:
            await self._lifecycle_factory(session).complete(claimed_run=claimed_run)

    # 1. 输入：调用方传入的 self、claimed_run、error_code。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresRunExecutor 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _fail(self, *, claimed_run: ClaimedRun, error_code: str) -> None:
        async with self._sessions() as session:
            await self._lifecycle_factory(session).fail(
                claimed_run=claimed_run,
                error_code=error_code,
            )


# 1. 输入：调用方传入的 session_factory、config、worker_checkpoint_database_url、clock。
# 2. 逻辑：组装任务、投影或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 PostgresRunExecutor；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def build_postgres_run_executor(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    config: RunExecutorConfig,
    worker_checkpoint_database_url: str,
    clock: Clock,
) -> PostgresRunExecutor:
    """Build the production adapter from trusted Worker-process configuration only."""
    checkpointer_factory = PostgresCheckpointerFactory(
        config=PostgresCheckpointerConfig(database_url=worker_checkpoint_database_url),
        dependency=ApprovedCheckpointerDependency(
            langgraph_version="1.2.11",
            postgres_saver_version="3.1.2",
        ),
    )
    return PostgresRunExecutor(
        session_factory=session_factory,
        config=config,
        checkpointer_factory=checkpointer_factory,
        graph=GraphRuntimeNotEnabledAdapter(),
        clock=clock,
    )
