"""Read-only Case Q&A Agent contract."""

from __future__ import annotations

from typing import Protocol

from packages.schemas.agent_output_types import CaseQaAgentOutput
from packages.schemas.agent_types import (
    AgentName,
    AgentNodeId,
    AgentResultStatus,
    TrustedRunContext,
)
from packages.schemas.context_types import EphemeralAgentContext
from packages.schemas.tool_types import AgentToolName


class CaseQaLoop(Protocol):
    # 1. 输入：调用方传入的 self、context、ephemeral_context、output_schema、allowed_tools。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 CaseQaLoop 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseQaAgentOutput；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        output_schema: type[CaseQaAgentOutput],
        allowed_tools: frozenset[AgentToolName],
    ) -> CaseQaAgentOutput: ...


class CaseQaAgent:
    """Answers from the scoped Case only and never proposes a domain mutation."""

    _ALLOWED_TOOLS = frozenset(
        {
            AgentToolName.READ_CASE_PROJECTION,
            AgentToolName.READ_EVIDENCE,
            AgentToolName.READ_DRAFT_DIFF,
            AgentToolName.SEARCH_CURRENT_CASE_READONLY,
        }
    )

    # 1. 输入：调用方传入的 self、loop。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 CaseQaAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, *, loop: CaseQaLoop) -> None:
        self._loop = loop

    # 1. 输入：调用方传入的 self、context、ephemeral_context。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 CaseQaAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseQaAgentOutput；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
    ) -> CaseQaAgentOutput:
        if context.agent is not AgentName.CASE_QA or context.node_id is not AgentNodeId.CASE_QA:
            raise ValueError("Case Q&A Agent requires a trusted Case Q&A context")
        if (
            ephemeral_context.agent is not AgentName.CASE_QA
            or ephemeral_context.manifest.agent is not AgentName.CASE_QA
        ):
            raise ValueError("Case Q&A context projection does not match the trusted Agent")
        output = await self._loop.run(
            context=context,
            ephemeral_context=ephemeral_context,
            output_schema=CaseQaAgentOutput,
            allowed_tools=self._ALLOWED_TOOLS,
        )
        if output.status is AgentResultStatus.COMPLETED and not output.parts:
            raise ValueError("completed Case Q&A output must include an answer or explicit no-answer")
        return output
