"""Run the compiled six-Agent graph on the checkpoint thread owned by one durable Run."""

from __future__ import annotations

from typing import Any, Protocol

from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from apps.api.app.services.run_lifecycle_service import ClaimedRun
from apps.worker.worker.runtime.executor import (
    INVALID_CHECKPOINT_THREAD,
    GraphExecutionResult,
    GraphExecutionStatus,
)
from packages.agent_graph.graph import GraphExecutionError
from packages.agent_graph.state_adapter import state_from_graph_values, state_to_graph_values
from packages.schemas.agent_state import AgentGraphState
from packages.schemas.agent_types import AgentNodeId


class GraphRunBootstrap(Protocol):
    """Loads Run-scoped inputs from PostgreSQL truth; never from a task payload."""

    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：为尚无检查点的 Run 构造引用式初始状态（预算账户、配置引用均为幂等创建）。
    # 3. 输出：返回签名约定的 AgentGraphState。
    # 4. 为什么：初始状态必须由服务端真相派生，Celery 消息里不携带任何业务内容。
    async def initial_state(self, *, claimed_run: ClaimedRun) -> AgentGraphState: ...

    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：若本 Run 因等待人工而被重新投递，返回已持久化的审批决定；否则返回 None。
    # 3. 输出：返回签名约定的 object | None。
    # 4. 为什么：恢复值决定使用 Command(resume=...) 还是继续执行，二者不能混用。
    async def resume_value(self, *, claimed_run: ClaimedRun) -> object | None: ...

    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：返回本 Worker 最近一次心跳续租后的 ClaimedRun（版本号已递增）。
    # 3. 输出：返回签名约定的 ClaimedRun。
    # 4. 为什么：节点心跳会递增 Run 版本，终态转移必须使用最新版本，否则会被判为租约丢失。
    async def current_claim(self, *, claimed_run: ClaimedRun) -> ClaimedRun: ...


class SixAgentGraphRuntime:
    """Plan 02 ``GraphExecutionPort`` backed by the compiled six-Agent graph."""

    # 1. 输入：调用方传入的 self、graph、bootstrap、recursion_limit。
    # 2. 逻辑：保存已编译图与 Run 级引导端口，并校验递归上限足够覆盖最长合法路径。
    # 3. 输出：返回签名约定的 None。
    # 4. 为什么：图只编译一次；每个 Run 仅在此处绑定线程与恢复方式。
    def __init__(
        self, *, graph: CompiledStateGraph[Any, Any, Any, Any],
        bootstrap: GraphRunBootstrap, recursion_limit: int = 25
    ) -> None:
        if recursion_limit < 15:
            raise ValueError("recursion_limit must cover supervisor, three Draft rounds and finalize")
        self._graph = graph
        self._bootstrap = bootstrap
        self._recursion_limit = recursion_limit

    # 1. 输入：调用方传入的 self、claimed_run、thread_id、checkpointer。
    # 2. 逻辑：校验线程标识后，按“新 Run / 崩溃续跑 / 人工恢复”三种情况调用图并归一化结果。
    # 3. 输出：返回签名约定的 GraphExecutionResult。
    # 4. 为什么：线程必须等于 run_id；重发初始状态会清空检查点，所以仅在无检查点时发送。
    async def execute(
        self, *, claimed_run: ClaimedRun, thread_id: str, checkpointer: object
    ) -> GraphExecutionResult:
        del checkpointer  # The approved Checkpointer is bound at compile time, never swapped per Run.
        if thread_id != claimed_run.checkpoint_thread_id or thread_id != str(claimed_run.run_id):
            raise ValueError(INVALID_CHECKPOINT_THREAD)
        config: dict[str, object] = {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": self._recursion_limit,
        }
        resume_value = await self._bootstrap.resume_value(claimed_run=claimed_run)
        snapshot = await self._graph.aget_state(config)  # type: ignore[arg-type]
        if resume_value is not None:
            await self._graph.ainvoke(Command(resume=resume_value), config=config)  # type: ignore[call-overload]
        elif snapshot.created_at is None:
            initial = await self._bootstrap.initial_state(claimed_run=claimed_run)
            if initial.run_id != claimed_run.run_id or initial.tenant_id != claimed_run.tenant_id:
                raise GraphExecutionError("initial graph state does not belong to the claimed Run")
            await self._graph.ainvoke(state_to_graph_values(initial), config=config)  # type: ignore[call-overload]
        else:
            await self._graph.ainvoke(None, config=config)  # type: ignore[call-overload]

        final = await self._graph.aget_state(config)  # type: ignore[arg-type]
        current = await self._bootstrap.current_claim(claimed_run=claimed_run)
        _require_same_run(claimed_run=claimed_run, current=current)
        if AgentNodeId.AWAIT_HUMAN.value in final.next:
            state = state_from_graph_values(final.values)
            if state.interrupt_ref is None:
                raise GraphExecutionError("the graph paused without a durable interrupt reference")
            return GraphExecutionResult(
                status=GraphExecutionStatus.AWAITING_HUMAN, claimed_run=current
            )
        if final.next:
            raise GraphExecutionError("the graph stopped outside a validated terminal boundary")
        return GraphExecutionResult(status=GraphExecutionStatus.COMPLETED, claimed_run=current)


# 1. 输入：调用方传入的 claimed_run、current。
# 2. 逻辑：确认续租后的 ClaimedRun 仍属于同一 Run、租户与 Worker。
# 3. 输出：返回签名约定的 None。
# 4. 为什么：终态转移只能作用于本 Worker 持有的同一个 Run，防止跨 Run 串写。
def _require_same_run(*, claimed_run: ClaimedRun, current: ClaimedRun) -> None:
    same_identity = (
        current.run_id == claimed_run.run_id
        and current.tenant_id == claimed_run.tenant_id
        and current.lease_owner == claimed_run.lease_owner
    )
    if not same_identity:
        raise GraphExecutionError("the refreshed lease does not belong to the executing Run")


__all__ = ["GraphRunBootstrap", "SixAgentGraphRuntime"]
