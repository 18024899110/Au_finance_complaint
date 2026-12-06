"""Compliance Agent proposal contract; deterministic findings stay authoritative."""

from __future__ import annotations

from typing import Protocol

from packages.schemas.agent_output_types import ComplianceAgentProposal
from packages.schemas.agent_types import (
    AgentDomainResultRef,
    AgentName,
    AgentNodeId,
    TrustedRunContext,
)
from packages.schemas.context_types import EphemeralAgentContext
from packages.schemas.tool_types import AgentToolName


class ComplianceLoop(Protocol):
    # 1. 输入：调用方传入的 self、context、ephemeral_context、output_schema、allowed_tools。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 ComplianceLoop 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceAgentProposal；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        output_schema: type[ComplianceAgentProposal],
        allowed_tools: frozenset[AgentToolName],
    ) -> ComplianceAgentProposal: ...


class ComplianceAgent:
    """Proposes semantic findings after a deterministic check; it is never an approver or editor."""

    _ALLOWED_TOOLS = frozenset(
        {
            AgentToolName.READ_FULL_DRAFT_BUNDLE,
            AgentToolName.READ_USED_EXPERIENCE_REFERENCES,
            AgentToolName.RUN_DETERMINISTIC_CHECKS,
            AgentToolName.PROPOSE_FINDINGS,
        }
    )

    # 1. 输入：调用方传入的 self、loop。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ComplianceAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, *, loop: ComplianceLoop) -> None:
        self._loop = loop

    # 1. 输入：调用方传入的 self、context、ephemeral_context、deterministic_check_ref。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 ComplianceAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceAgentProposal；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        deterministic_check_ref: AgentDomainResultRef,
    ) -> ComplianceAgentProposal:
        _require_compliance_context(context=context, ephemeral_context=ephemeral_context)
        _require_deterministic_check(deterministic_check_ref)
        proposal = await self._loop.run(
            context=context,
            ephemeral_context=ephemeral_context,
            output_schema=ComplianceAgentProposal,
            allowed_tools=self._ALLOWED_TOOLS,
        )
        _validate_proposal(proposal)
        return proposal


# 1. 输入：调用方传入的 context、ephemeral_context。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _require_compliance_context(
    *, context: TrustedRunContext, ephemeral_context: EphemeralAgentContext
) -> None:
    if context.agent is not AgentName.COMPLIANCE or context.node_id is not AgentNodeId.COMPLIANCE:
        raise ValueError("Compliance Agent requires a trusted Compliance context")
    if (
        ephemeral_context.agent is not AgentName.COMPLIANCE
        or ephemeral_context.manifest.agent is not AgentName.COMPLIANCE
    ):
        raise ValueError("Compliance context projection does not match the trusted Agent")


# 1. 输入：调用方传入的 deterministic_check_ref。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _require_deterministic_check(deterministic_check_ref: AgentDomainResultRef) -> None:
    if deterministic_check_ref.result_type != "deterministic_compliance_check":
        raise ValueError("Compliance semantic review requires a deterministic compliance check")


# 1. 输入：调用方传入的 proposal。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _validate_proposal(proposal: ComplianceAgentProposal) -> None:
    if any(
        finding.proposed_severity == "critical" for finding in proposal.semantic_finding_proposals
    ) and not proposal.requires_human_review:
        raise ValueError("critical Compliance findings require human review")
