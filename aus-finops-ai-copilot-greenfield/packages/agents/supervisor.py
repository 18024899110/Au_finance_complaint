"""Supervisor shell: one structured proposal followed by deterministic validation."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from packages.agent_graph.input_types import InputRouterFeatures
from packages.agent_graph.routing import ExecutionPlanValidator
from packages.agent_harness.capability_gate import CapabilitySnapshot
from packages.schemas.agent_output_types import SupervisorPlanProposal
from packages.schemas.agent_types import (
    AgentName,
    AgentNodeId,
    TrustedRunContext,
    ValidatedExecutionPlan,
)
from packages.schemas.context_types import EphemeralAgentContext


class SupervisorProposalProvider(Protocol):
    """Model Gateway adapter boundary; output is ephemeral and schema-constrained."""

    # 1. 输入：调用方传入的 self、context、ephemeral_context、features。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 SupervisorProposalProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 SupervisorPlanProposal；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def propose(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        features: InputRouterFeatures,
    ) -> SupervisorPlanProposal: ...


class ValidatedPlanStore(Protocol):
    # 1. 输入：调用方传入的 self、context、validated_plan、parent_plan_id。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ValidatedPlanStore 所属的业务约束。
    # 3. 输出：返回签名约定的 ValidatedExecutionPlan；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def persist_code_validated(
        self,
        *,
        context: TrustedRunContext,
        validated_plan: ValidatedExecutionPlan,
        parent_plan_id: UUID | None,
    ) -> ValidatedExecutionPlan: ...


class SupervisorAgent:
    """The Supervisor has no Tool loop and cannot execute or persist its raw proposal itself."""

    # 1. 输入：调用方传入的 self、proposal_provider、plan_service、plan_validator。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 SupervisorAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(
        self,
        *,
        proposal_provider: SupervisorProposalProvider,
        plan_service: ValidatedPlanStore,
        plan_validator: ExecutionPlanValidator | None = None,
    ) -> None:
        self._proposal_provider = proposal_provider
        self._plan_service = plan_service
        self._plan_validator = plan_validator or ExecutionPlanValidator()

    # 1. 输入：调用方传入的 self、context、ephemeral_context、features、capabilities。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 SupervisorAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 ValidatedExecutionPlan；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        features: InputRouterFeatures,
        capabilities: CapabilitySnapshot,
    ) -> ValidatedExecutionPlan:
        if context.agent is not AgentName.SUPERVISOR or context.node_id is not AgentNodeId.SUPERVISOR:
            raise ValueError("Supervisor Agent requires a trusted Supervisor context")
        proposal = await self._proposal_provider.propose(
            context=context, ephemeral_context=ephemeral_context, features=features
        )
        validated = self._plan_validator.validate(
            proposal=proposal,
            features=features,
            capabilities=capabilities,
            graph_config_version=str(context.runtime_configuration.graph_configuration_id),
        )
        return await self._plan_service.persist_code_validated(
            context=context, validated_plan=validated, parent_plan_id=None
        )
