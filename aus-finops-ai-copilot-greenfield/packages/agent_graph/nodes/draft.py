"""Pure Draft graph-node adapter."""

from collections.abc import Mapping

from packages.agents.draft import DraftAgent
from packages.schemas.agent_output_types import DraftAgentProposal
from packages.schemas.agent_types import AgentNodeId, TrustedRunContext
from packages.schemas.context_types import EphemeralAgentContext


# 1. 输入：调用方传入的 agent、context、ephemeral_context。
# 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftAgentProposal；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
async def run_draft_node(
    *,
    agent: DraftAgent,
    context: TrustedRunContext,
    ephemeral_context: EphemeralAgentContext,
) -> DraftAgentProposal:
    return await agent.run(context=context, ephemeral_context=ephemeral_context)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AgentNodeId；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def next_node_after_draft() -> AgentNodeId:
    """Draft candidates always enter Compliance before any terminal graph state."""
    return AgentNodeId.COMPLIANCE


# 1. 输入：调用方传入的 proposal、stored_section_text。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AgentNodeId；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def next_node_after_manual_draft_analysis(
    *, proposal: DraftAgentProposal, stored_section_text: Mapping[str, str]
) -> AgentNodeId:
    """Reject a model rewrite of a saved human edit before Citation/Compliance can continue."""
    proposed = {section.section_id: section.text for section in proposal.generated_sections}
    if len(proposed) != len(proposal.generated_sections) or proposed != dict(stored_section_text):
        return AgentNodeId.AWAIT_HUMAN
    return AgentNodeId.COMPLIANCE
