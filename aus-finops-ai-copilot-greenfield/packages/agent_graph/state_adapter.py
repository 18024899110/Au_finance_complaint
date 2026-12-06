"""Convert the reference-only Agent graph state to and from checkpoint-safe values."""

from __future__ import annotations

from collections.abc import Mapping
from uuid import UUID, uuid5

from packages.schemas.agent_state import AgentGraphState
from packages.schemas.agent_types import (
    AGENT_NODE_IDS,
    AgentName,
    AgentNodeId,
    AgentRuntimeConfigurationRef,
    TrustedRunContext,
)

_NODE_OPERATION_NAMESPACE = UUID("6f1c0b7e-3b0a-4d5e-9f21-2c4a7d8e1b30")


# 1. 输入：调用方传入的 state。
# 2. 逻辑：把引用式状态转换为可被 Checkpointer 序列化的纯 JSON 值。
# 3. 输出：返回签名约定的 dict[str, object]。
# 4. 为什么：UUID/枚举不能直接进入 PostgreSQL Checkpointer，统一在此处转换。
def state_to_graph_values(state: AgentGraphState) -> dict[str, object]:
    return state.model_dump(mode="json")


# 1. 输入：调用方传入的 values。
# 2. 逻辑：用 Pydantic 校验器重建状态，拒绝任何含原文的任意字典。
# 3. 输出：返回签名约定的 AgentGraphState。
# 4. 为什么：LangGraph 只保证透传字典，引用式约束必须在此处重新强制执行。
def state_from_graph_values(values: Mapping[str, object]) -> AgentGraphState:
    return AgentGraphState.model_validate(dict(values))


# 1. 输入：调用方传入的 state、node_id。
# 2. 逻辑：按“Run + 节点 + 该节点第几次执行”派生稳定的幂等键。
# 3. 输出：返回签名约定的 str。
# 4. 为什么：崩溃重试时同一节点必须命中同一条 RunOperation 记录，而草稿修复轮次必须区分。
def node_operation_key(*, state: AgentGraphState, node_id: AgentNodeId) -> str:
    if node_id not in AGENT_NODE_IDS:
        raise ValueError("only the six Agent nodes own durable domain operations")
    return f"{node_id.value}:{node_execution_round(state=state, node_id=node_id)}"


# 1. 输入：调用方传入的 state、node_id。
# 2. 逻辑：统计该节点在已完成序列中的出现次数，作为当前执行轮次。
# 3. 输出：返回签名约定的 int。
# 4. 为什么：Draft 最多执行三轮，轮次是状态里唯一可用的稳定区分依据。
def node_execution_round(*, state: AgentGraphState, node_id: AgentNodeId) -> int:
    return sum(1 for completed in state.completed_node_ids if completed is node_id)


# 1. 输入：调用方传入的 state、node_id。
# 2. 逻辑：由幂等键派生确定性的 operation_id。
# 3. 输出：返回签名约定的 UUID。
# 4. 为什么：预算扣减和审计都要求“同一节点同一轮次”永远得到同一个操作标识。
def node_operation_id(*, state: AgentGraphState, node_id: AgentNodeId) -> UUID:
    return uuid5(
        _NODE_OPERATION_NAMESPACE,
        f"{state.run_id}:{node_operation_key(state=state, node_id=node_id)}",
    )


# 1. 输入：调用方传入的 state、node_id、runtime_configuration。
# 2. 逻辑：仅从已校验状态和服务端配置构造受信上下文，不读取任何模型输出。
# 3. 输出：返回签名约定的 TrustedRunContext。
# 4. 为什么：权限、租户、预算边界必须由确定性代码提供，模型无法伪造。
def trusted_context_for_node(
    *,
    state: AgentGraphState,
    node_id: AgentNodeId,
    runtime_configuration: AgentRuntimeConfigurationRef,
) -> TrustedRunContext:
    if node_id not in AGENT_NODE_IDS:
        raise ValueError("trusted context can only be created for the six Agent nodes")
    if runtime_configuration.bundle_hash != state.runtime_configuration_ref.content_hash:
        raise ValueError("runtime configuration does not match the checkpointed Run configuration")
    return TrustedRunContext(
        tenant_id=state.tenant_id,
        case_id=state.case_id,
        conversation_id=state.conversation_id,
        turn_id=state.turn_id,
        run_id=state.run_id,
        triggering_actor_id=state.triggering_actor_id,
        agent=AgentName(node_id.value),
        node_id=node_id,
        operation_id=node_operation_id(state=state, node_id=node_id),
        runtime_configuration=runtime_configuration,
    )


# 1. 输入：调用方传入的 state、node_id、proposed。
# 2. 逻辑：把节点提交的引用式更新合并进状态，并强制推进当前节点与计划步指针。
# 3. 输出：返回签名约定的 AgentGraphState。
# 4. 为什么：身份字段与完成序列只能由图代码推进，节点执行器不能改写 Run 身份。
def advance_state(
    *, state: AgentGraphState, node_id: AgentNodeId, proposed: AgentGraphState
) -> AgentGraphState:
    completed = proposed.completed_node_ids
    if completed == state.completed_node_ids:
        completed = state.completed_node_ids + (node_id,)
    if completed[: len(state.completed_node_ids)] != state.completed_node_ids:
        raise ValueError("a node cannot remove or reorder completed nodes")
    if completed[-1] is not node_id:
        raise ValueError("the executed node must be the last completed node")
    merged = proposed.model_copy(
        update={
            "schema_version": "2",
            "run_id": state.run_id,
            "turn_id": state.turn_id,
            "conversation_id": state.conversation_id,
            "tenant_id": state.tenant_id,
            "case_id": state.case_id,
            "triggering_actor_id": state.triggering_actor_id,
            "turn_request_message_id": state.turn_request_message_id,
            "turn_type": state.turn_type,
            "runtime_configuration_ref": state.runtime_configuration_ref,
            "completed_node_ids": completed,
            "current_node_id": node_id,
            "plan_step_index": state.plan_step_index + 1,
        }
    )
    return AgentGraphState.model_validate(merged.model_dump(mode="python"))
