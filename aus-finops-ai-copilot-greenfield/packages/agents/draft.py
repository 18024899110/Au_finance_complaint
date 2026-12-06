"""Draft Agent proposal contract; persistence remains a Plan 06 responsibility."""

from __future__ import annotations

from typing import Protocol

from packages.schemas.agent_output_types import DraftAgentProposal
from packages.schemas.agent_types import AgentName, AgentNodeId, TrustedRunContext
from packages.schemas.context_types import EphemeralAgentContext
from packages.schemas.tool_types import AgentToolName


class DraftLoop(Protocol):
    # 1. 输入：调用方传入的 self、context、ephemeral_context、output_schema、allowed_tools。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 DraftLoop 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftAgentProposal；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        output_schema: type[DraftAgentProposal],
        allowed_tools: frozenset[AgentToolName],
    ) -> DraftAgentProposal: ...


class DraftAgent:
    """Produces a constrained candidate proposal and cannot persist, approve, or export it."""

    _ALLOWED_TOOLS = frozenset(
        {
            AgentToolName.READ_ALLOWED_EVIDENCE,
            AgentToolName.READ_POLICY_EVIDENCE,
            AgentToolName.CREATE_DRAFT_CANDIDATE,
        }
    )

    # 1. 输入：调用方传入的 self、loop。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 DraftAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, *, loop: DraftLoop) -> None:
        self._loop = loop

    # 1. 输入：调用方传入的 self、context、ephemeral_context。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 DraftAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftAgentProposal；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
    ) -> DraftAgentProposal:
        _require_draft_context(context=context, ephemeral_context=ephemeral_context)
        proposal = await self._loop.run(
            context=context,
            ephemeral_context=ephemeral_context,
            output_schema=DraftAgentProposal,
            allowed_tools=self._ALLOWED_TOOLS,
        )
        _validate_proposal(proposal)
        return proposal


# 1. 输入：调用方传入的 context、ephemeral_context。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _require_draft_context(
    *, context: TrustedRunContext, ephemeral_context: EphemeralAgentContext
) -> None:
    if context.agent is not AgentName.DRAFT or context.node_id is not AgentNodeId.DRAFT:
        raise ValueError("Draft Agent requires a trusted Draft context")
    if ephemeral_context.agent is not AgentName.DRAFT or ephemeral_context.manifest.agent is not AgentName.DRAFT:
        raise ValueError("Draft context projection does not match the trusted Agent")


# 1. 输入：调用方传入的 proposal。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _validate_proposal(proposal: DraftAgentProposal) -> None:
    affected = set(proposal.affected_section_ids)
    preserved = set(proposal.preserved_section_ids)
    generated = tuple(section.section_id for section in proposal.generated_sections)
    if len(affected) != len(proposal.affected_section_ids):
        raise ValueError("affected Draft sections must be unique")
    if len(preserved) != len(proposal.preserved_section_ids):
        raise ValueError("preserved Draft sections must be unique")
    if len(set(generated)) != len(generated) or set(generated) != affected:
        raise ValueError("Draft proposal must generate each affected section exactly once")
    if len(set(proposal.required_evidence_ids)) != len(proposal.required_evidence_ids):
        raise ValueError("required Evidence IDs must be unique")
    if len(set(proposal.required_policy_evidence_ids)) != len(proposal.required_policy_evidence_ids):
        raise ValueError("required Policy Evidence IDs must be unique")
    allowed_evidence = set(proposal.required_evidence_ids)
    allowed_policy_evidence = set(proposal.required_policy_evidence_ids)
    for section in proposal.generated_sections:
        for citation in section.citation_intents:
            if not set(citation.evidence_ids).issubset(allowed_evidence):
                raise ValueError("Draft citations can use only required Evidence IDs")
            if not set(citation.policy_evidence_ids).issubset(allowed_policy_evidence):
                raise ValueError("Draft citations can use only required Policy Evidence IDs")
