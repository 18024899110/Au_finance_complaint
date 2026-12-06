"""Pure Compliance graph-node adapter."""

from packages.agents.compliance import ComplianceAgent
from packages.schemas.agent_output_types import ComplianceAgentProposal
from packages.schemas.agent_types import (
    MAX_DRAFT_REPAIR_ROUNDS,
    AgentDomainResultRef,
    AgentNodeId,
    TrustedRunContext,
)
from packages.schemas.compliance import ComplianceStatus
from packages.schemas.context_types import EphemeralAgentContext


# 1. 输入：调用方传入的 agent、context、ephemeral_context、deterministic_check_ref。
# 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ComplianceAgentProposal；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
async def run_compliance_node(
    *,
    agent: ComplianceAgent,
    context: TrustedRunContext,
    ephemeral_context: EphemeralAgentContext,
    deterministic_check_ref: AgentDomainResultRef,
) -> ComplianceAgentProposal:
    return await agent.run(
        context=context,
        ephemeral_context=ephemeral_context,
        deterministic_check_ref=deterministic_check_ref,
    )


# 1. 输入：调用方传入的 proposal、persisted_status、completed_repair_rounds。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AgentNodeId；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def next_node_after_compliance(
    *,
    proposal: ComplianceAgentProposal,
    persisted_status: ComplianceStatus,
    completed_repair_rounds: int,
) -> AgentNodeId:
    """Route only bounded repairs; persisted Compliance risk is never model-downgradable."""
    if completed_repair_rounds < 0 or completed_repair_rounds > MAX_DRAFT_REPAIR_ROUNDS:
        raise ValueError("completed Draft repair rounds are outside the configured bound")
    if persisted_status is not ComplianceStatus.PASSED:
        return AgentNodeId.AWAIT_HUMAN
    if proposal.requires_human_review:
        return AgentNodeId.AWAIT_HUMAN
    if proposal.repairable:
        if completed_repair_rounds == MAX_DRAFT_REPAIR_ROUNDS:
            return AgentNodeId.AWAIT_HUMAN
        return AgentNodeId.DRAFT
    return AgentNodeId.FINALIZE
