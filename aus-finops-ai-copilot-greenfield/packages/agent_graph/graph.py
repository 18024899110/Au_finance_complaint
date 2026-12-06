"""Assemble the fixed six-Agent LangGraph with code-owned routing and a human interrupt.

The graph owns topology, plan-step progression and the Draft -> Compliance invariant.
Every side effect lives behind :class:`AgentNodeExecutor`, which the Worker implements
with cancellation/lease checks, budgets, context hydration, the Agent call, the durable
domain operation, a safe event and a lease heartbeat.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

from packages.agent_graph.state_adapter import (
    advance_state,
    state_from_graph_values,
    state_to_graph_values,
    trusted_context_for_node,
)
from packages.schemas.agent_state import AgentGraphState
from packages.schemas.agent_types import (
    AGENT_NODE_IDS,
    AgentNodeId,
    AgentRuntimeConfigurationRef,
    TrustedRunContext,
)

GRAPH_NODE_COUNT: int = len(AGENT_NODE_IDS) + 2


class GraphExecutionError(RuntimeError):
    """The graph stopped outside a validated path or a node broke a code-owned invariant."""


@dataclass(frozen=True, slots=True)
class AgentNodeCompletion:
    """Reference-only state produced by one Agent node and its code-chosen successor."""

    state: AgentGraphState
    next_node: AgentNodeId


class AgentNodeExecutor(Protocol):
    """Worker-side effects for one node; never receives raw model-controlled routing."""

    # 1. 输入：调用方传入的 self、run_id。
    # 2. 逻辑：从已审批的配置版本加载本 Run 绑定的运行时配置引用。
    # 3. 输出：返回签名约定的 AgentRuntimeConfigurationRef。
    # 4. 为什么：配置标识只能来自数据库真相，不能来自检查点里的任意字典。
    async def load_runtime_configuration(
        self, *, run_id: UUID, tenant_id: UUID
    ) -> AgentRuntimeConfigurationRef: ...

    # 1. 输入：调用方传入的 self、state、context。
    # 2. 逻辑：按固定顺序执行取消/租约检查、节点预算、上下文、Agent、领域提交、安全事件与心跳。
    # 3. 输出：返回签名约定的 AgentNodeCompletion。
    # 4. 为什么：把副作用集中在 Worker 适配器，图本身只负责拓扑与状态推进。
    async def run_agent_node(
        self, *, state: AgentGraphState, context: TrustedRunContext
    ) -> AgentNodeCompletion: ...

    # 1. 输入：调用方传入的 self、state、resume_value。
    # 2. 逻辑：核对持久化的人工决定后给出恢复后的下一节点。
    # 3. 输出：返回签名约定的 AgentNodeId；过期或外来的决定显式失败。
    # 4. 为什么：恢复值来自外部请求，必须对照数据库中的审批记录再路由。
    async def route_after_human(
        self, *, state: AgentGraphState, resume_value: object
    ) -> AgentNodeId: ...

    # 1. 输入：调用方传入的 self、state。
    # 2. 逻辑：写入终态结果引用并发出完成前必须落库的事件。
    # 3. 输出：返回签名约定的 AgentGraphState。
    # 4. 为什么：终态必须与领域结果引用一起持久化，而不是只存在于进程内存。
    async def finalize(self, *, state: AgentGraphState) -> AgentGraphState: ...


@dataclass(frozen=True, slots=True)
class AgentGraphDependencies:
    """Approved dependencies injected by the Worker composition root."""

    executor: AgentNodeExecutor


# The only successors each node may have. This table is exactly the set of validated
# paths, so no model output can create an edge.
_ALLOWED_SUCCESSORS: dict[AgentNodeId, frozenset[AgentNodeId]] = {
    AgentNodeId.SUPERVISOR: frozenset(
        {
            AgentNodeId.CASE_FACTS,
            AgentNodeId.CASE_QA,
            AgentNodeId.DRAFT,
            AgentNodeId.COMPLIANCE,
        }
    ),
    AgentNodeId.CASE_FACTS: frozenset({AgentNodeId.POLICY}),
    AgentNodeId.POLICY: frozenset({AgentNodeId.DRAFT}),
    AgentNodeId.DRAFT: frozenset({AgentNodeId.COMPLIANCE}),
    AgentNodeId.COMPLIANCE: frozenset(
        {AgentNodeId.CASE_QA, AgentNodeId.DRAFT, AgentNodeId.AWAIT_HUMAN, AgentNodeId.FINALIZE}
    ),
    AgentNodeId.CASE_QA: frozenset({AgentNodeId.FINALIZE}),
    AgentNodeId.AWAIT_HUMAN: frozenset({AgentNodeId.COMPLIANCE, AgentNodeId.FINALIZE}),
    AgentNodeId.FINALIZE: frozenset(),
}


# 1. 输入：调用方传入的 current、successor。
# 2. 逻辑：拒绝不在静态后继表中的边。
# 3. 输出：返回签名约定的 AgentNodeId。
# 4. 为什么：图的边只能由代码决定，这是“模型不能创造边”的最后一道闸。
def require_allowed_successor(*, current: AgentNodeId, successor: AgentNodeId) -> AgentNodeId:
    if successor not in _ALLOWED_SUCCESSORS[current]:
        raise GraphExecutionError(
            f"graph policy forbids the edge {current.value} -> {successor.value}"
        )
    return successor


# 1. 输入：调用方传入的 dependencies、checkpointer。
# 2. 逻辑：组装六个 Agent 节点与 await_human/finalize 内部节点，并绑定检查点存储。
# 3. 输出：返回签名约定的 CompiledStateGraph。
# 4. 为什么：图只编译一次，线程标识由调用方在运行时传入，且必须等于 run_id。
def build_six_agent_graph(
    *, dependencies: AgentGraphDependencies, checkpointer: BaseCheckpointSaver[Any]
) -> CompiledStateGraph[Any, Any, Any, Any]:
    builder = StateGraph(AgentGraphState)
    for node_id in AGENT_NODE_IDS:
        builder.add_node(node_id.value, _agent_node(dependencies, node_id))
    builder.add_node(AgentNodeId.AWAIT_HUMAN.value, _await_human_node(dependencies))
    builder.add_node(AgentNodeId.FINALIZE.value, _finalize_node(dependencies))
    builder.add_edge(START, AgentNodeId.SUPERVISOR.value)
    builder.add_edge(AgentNodeId.FINALIZE.value, END)
    return builder.compile(checkpointer=checkpointer)


def _agent_node(dependencies: AgentGraphDependencies, node_id: AgentNodeId):  # type: ignore[no-untyped-def]
    async def run(state: dict[str, object]) -> Command[Any]:
        current = state_from_graph_values(state)
        if node_id in current.completed_node_ids:
            raise GraphExecutionError(
                "LangGraph must resume after a completed node instead of re-executing it"
            )
        runtime_configuration = await dependencies.executor.load_runtime_configuration(
            run_id=current.run_id, tenant_id=current.tenant_id
        )
        context = trusted_context_for_node(
            state=current, node_id=node_id, runtime_configuration=runtime_configuration
        )
        completion = await dependencies.executor.run_agent_node(state=current, context=context)
        require_allowed_successor(current=node_id, successor=completion.next_node)
        updated = advance_state(state=current, node_id=node_id, proposed=completion.state)
        return Command(
            update=state_to_graph_values(updated), goto=completion.next_node.value
        )

    return run


def _await_human_node(dependencies: AgentGraphDependencies):  # type: ignore[no-untyped-def]
    async def run(state: dict[str, object]) -> Command[Any]:
        current = state_from_graph_values(state)
        interrupt_ref = current.interrupt_ref
        if interrupt_ref is None:
            raise GraphExecutionError(
                "await_human requires a durable interrupt opened by the preceding node"
            )
        # Only identifiers travel into the interrupt payload. The durable review task
        # was committed by the preceding node, so re-running this node on resume is safe.
        decision = interrupt(
            {
                "interrupt_id": str(interrupt_ref.interrupt_id),
                "interrupt_type": interrupt_ref.interrupt_type.value,
                "domain_task_id": str(interrupt_ref.domain_task_id),
            }
        )
        successor = require_allowed_successor(
            current=AgentNodeId.AWAIT_HUMAN,
            successor=await dependencies.executor.route_after_human(
                state=current, resume_value=decision
            ),
        )
        updated = advance_state(
            state=current,
            node_id=AgentNodeId.AWAIT_HUMAN,
            proposed=current.model_copy(update={"interrupt_ref": None}),
        )
        return Command(update=state_to_graph_values(updated), goto=successor.value)

    return run


def _finalize_node(dependencies: AgentGraphDependencies):  # type: ignore[no-untyped-def]
    async def run(state: dict[str, object]) -> dict[str, object]:
        current = state_from_graph_values(state)
        finalized = await dependencies.executor.finalize(state=current)
        updated = advance_state(
            state=current, node_id=AgentNodeId.FINALIZE, proposed=finalized
        )
        return state_to_graph_values(updated)

    return run
