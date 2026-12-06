"""Graph-node adapter that does not gain database write authority."""

from packages.agents.case_facts import CaseFactsAgent
from packages.schemas.agent_output_types import CaseFactsAgentOutput, FactScanManifest
from packages.schemas.agent_types import TrustedRunContext
from packages.schemas.context_types import EphemeralAgentContext


# 1. 输入：调用方传入的 agent、context、ephemeral_context、scan。
# 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 CaseFactsAgentOutput；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
async def run_case_facts_node(
    *,
    agent: CaseFactsAgent,
    context: TrustedRunContext,
    ephemeral_context: EphemeralAgentContext,
    scan: FactScanManifest,
) -> CaseFactsAgentOutput:
    return await agent.run(context=context, ephemeral_context=ephemeral_context, scan=scan)
