"""Bounded in-memory ReAct-style loop for non-Supervisor Agent nodes."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel

from packages.agent_harness.tool_gateway import ToolGateway
from packages.schemas.agent_types import TrustedRunContext
from packages.schemas.context_types import EphemeralAgentContext
from packages.schemas.tool_types import AgentToolCall, AgentToolName, ToolExecutionResult


class AgentLoopLimitReached(RuntimeError):
    """The configured finite tool-loop limit was consumed without a final structured result."""


class AgentLoopToolDenied(PermissionError):
    """The model attempted a Tool not granted to this Agent node."""


class AgentLoopModel(Protocol):
    # 1. 输入：调用方传入的 self、context、ephemeral_context、tool_results、output_schema。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 AgentLoopModel 所属的业务约束。
    # 3. 输出：返回签名约定的 BaseModel | AgentToolCall；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def decide(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        tool_results: tuple[ToolExecutionResult, ...],
        output_schema: type[BaseModel],
    ) -> BaseModel | AgentToolCall: ...


class BoundedAgentLoop:
    """Holds untrusted tool bodies only in stack-local results for one node execution."""

    # 1. 输入：调用方传入的 self、model、tool_gateway、max_tool_calls。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 BoundedAgentLoop 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, *, model: AgentLoopModel, tool_gateway: ToolGateway, max_tool_calls: int) -> None:
        if max_tool_calls < 0:
            raise ValueError("maximum Tool calls cannot be negative")
        self._model = model
        self._tool_gateway = tool_gateway
        self._max_tool_calls = max_tool_calls

    # 1. 输入：调用方传入的 self、context、ephemeral_context、output_schema、allowed_tools。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 BoundedAgentLoop 所属的业务约束。
    # 3. 输出：返回签名约定的 BaseModel；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        output_schema: type[BaseModel],
        allowed_tools: frozenset[AgentToolName],
    ) -> BaseModel:
        tool_results: list[ToolExecutionResult] = []
        for _ in range(self._max_tool_calls + 1):
            decision = await self._model.decide(
                context=context,
                ephemeral_context=ephemeral_context,
                tool_results=tuple(tool_results),
                output_schema=output_schema,
            )
            if isinstance(decision, AgentToolCall):
                if decision.tool_name not in allowed_tools:
                    raise AgentLoopToolDenied(f"Tool {decision.tool_name.value} is not allowed in this node")
                if len(tool_results) >= self._max_tool_calls:
                    raise AgentLoopLimitReached("maximum Tool calls reached before a final result")
                tool_results.append(await self._tool_gateway.invoke(context=context, call=decision))
                continue
            try:
                return output_schema.model_validate(decision)
            except ValueError as error:
                raise ValueError("Agent loop model result does not match the required output schema") from error
        raise AgentLoopLimitReached("maximum Tool calls reached before a final result")
