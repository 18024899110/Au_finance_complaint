"""Persist validated Supervisor plans as immutable, tenant-scoped records."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import AgentPlanVersion
from apps.api.app.repositories.agent_harness_repository import (
    AgentHarnessRepository,
    HarnessConflictError,
)
from packages.schemas.agent_output_types import SupervisorPlanProposal
from packages.schemas.agent_types import (
    AgentName,
    AgentNodeId,
    TrustedRunContext,
    ValidatedExecutionPlan,
    ValidatedPlanStep,
)


class AgentPlanService:
    """Writes validated plans without owning a transaction boundary."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentPlanService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = AgentHarnessRepository(session)

    # 1. 输入：调用方传入的 self、context、proposal、parent_plan_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentPlanService 所属的业务约束。
    # 3. 输出：返回签名约定的 ValidatedExecutionPlan；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def persist_validated(
        self,
        *,
        context: TrustedRunContext,
        proposal: SupervisorPlanProposal,
        parent_plan_id: UUID | None,
    ) -> ValidatedExecutionPlan:
        if context.agent is not AgentName.SUPERVISOR or context.node_id is not AgentNodeId.SUPERVISOR:
            raise ValueError("only the Supervisor context can persist an execution plan")
        run = await self._repository.lock_run(
            tenant_id=context.tenant_id, case_id=context.case_id, run_id=context.run_id
        )
        if parent_plan_id is not None:
            parent = await self._repository.get_plan(
                tenant_id=context.tenant_id,
                run_id=context.run_id,
                plan_id=parent_plan_id,
                lock=True,
            )
            if parent is None:
                raise HarnessConflictError("replan parent is outside the trusted Run scope")
        plan_version = await self._repository.next_plan_version(
            tenant_id=context.tenant_id, run_id=context.run_id
        )
        plan_id = uuid4()
        steps = tuple(
            ValidatedPlanStep(
                step_id=uuid4(),
                sequence=index,
                node=node,
                reason_code=reason,
            )
            for index, (node, reason) in enumerate(
                zip(proposal.proposed_nodes, proposal.reason_codes, strict=True), start=1
            )
        )
        validation_hash = _plan_hash(
            plan_id=plan_id,
            plan_version=plan_version,
            turn_intents=proposal.turn_intents,
            steps=steps,
            parent_plan_id=parent_plan_id,
            configuration_hash=context.runtime_configuration.bundle_hash,
        )
        plan = ValidatedExecutionPlan(
            plan_id=plan_id,
            plan_version=plan_version,
            turn_intents=proposal.turn_intents,
            steps=steps,
            parent_plan_id=parent_plan_id,
            replan_reason_code="supervisor_replan" if parent_plan_id is not None else None,
            requires_human_review=proposal.requires_human_review,
            graph_config_version=str(context.runtime_configuration.graph_configuration_id),
            integrity_hash=validation_hash,
        )
        self._repository.add_plan(
            AgentPlanVersion(
                plan_id=plan_id,
                tenant_id=context.tenant_id,
                run_id=context.run_id,
                plan_version=plan_version,
                parent_plan_id=parent_plan_id,
                turn_intents=[intent.value for intent in plan.turn_intents],
                ordered_steps=[
                    {
                        "step_id": str(step.step_id),
                        "sequence": step.sequence,
                        "node": step.node.value,
                        "reason_code": step.reason_code.value,
                        "required_capabilities": sorted(step.required_capabilities),
                    }
                    for step in steps
                ],
                step_count=len(steps),
                graph_configuration_id=context.runtime_configuration.graph_configuration_id,
                prompt_bundle_id=context.runtime_configuration.prompt_bundle_id,
                model_policy_id=context.runtime_configuration.model_policy_id,
                budget_policy_id=context.runtime_configuration.budget_policy_id,
                context_policy_id=context.runtime_configuration.context_policy_id,
                tool_policy_id=context.runtime_configuration.tool_policy_id,
                capability_activation_id=context.runtime_configuration.capability_activation_id,
                configuration_bundle_hash=context.runtime_configuration.bundle_hash,
                validation_status="validated",
                validation_hash=validation_hash,
                replan_reason_code=plan.replan_reason_code,
            )
        )
        run.validated_plan_id = plan_id
        run.runtime_configuration_bundle_hash = context.runtime_configuration.bundle_hash
        await self._session.flush()
        return plan

    # 1. 输入：调用方传入的 self、context、validated_plan、parent_plan_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentPlanService 所属的业务约束。
    # 3. 输出：返回签名约定的 ValidatedExecutionPlan；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def persist_code_validated(
        self,
        *,
        context: TrustedRunContext,
        validated_plan: ValidatedExecutionPlan,
        parent_plan_id: UUID | None,
    ) -> ValidatedExecutionPlan:
        """Persist a plan already accepted by the deterministic graph-policy validator."""
        if validated_plan.graph_config_version != str(
            context.runtime_configuration.graph_configuration_id
        ):
            raise ValueError("validated plan graph configuration does not match the trusted Run")
        run = await self._repository.lock_run(
            tenant_id=context.tenant_id, case_id=context.case_id, run_id=context.run_id
        )
        if parent_plan_id is not None:
            parent = await self._repository.get_plan(
                tenant_id=context.tenant_id,
                run_id=context.run_id,
                plan_id=parent_plan_id,
                lock=True,
            )
            if parent is None:
                raise HarnessConflictError("replan parent is outside the trusted Run scope")
        plan_version = await self._repository.next_plan_version(
            tenant_id=context.tenant_id, run_id=context.run_id
        )
        plan = validated_plan.model_copy(
            update={
                "plan_id": uuid4(),
                "plan_version": plan_version,
                "parent_plan_id": parent_plan_id,
                "replan_reason_code": "supervisor_replan" if parent_plan_id else None,
                "graph_config_version": str(context.runtime_configuration.graph_configuration_id),
            }
        )
        plan = plan.model_copy(
            update={
                "integrity_hash": _validated_plan_hash(
                    plan=plan, configuration_hash=context.runtime_configuration.bundle_hash
                )
            }
        )
        self._repository.add_plan(
            AgentPlanVersion(
                plan_id=plan.plan_id,
                tenant_id=context.tenant_id,
                run_id=context.run_id,
                plan_version=plan.plan_version,
                parent_plan_id=plan.parent_plan_id,
                turn_intents=[intent.value for intent in plan.turn_intents],
                ordered_steps=[
                    {
                        "step_id": str(step.step_id),
                        "sequence": step.sequence,
                        "node": step.node.value,
                        "reason_code": step.reason_code.value,
                        "required_capabilities": sorted(step.required_capabilities),
                    }
                    for step in plan.steps
                ],
                step_count=len(plan.steps),
                graph_configuration_id=context.runtime_configuration.graph_configuration_id,
                prompt_bundle_id=context.runtime_configuration.prompt_bundle_id,
                model_policy_id=context.runtime_configuration.model_policy_id,
                budget_policy_id=context.runtime_configuration.budget_policy_id,
                context_policy_id=context.runtime_configuration.context_policy_id,
                tool_policy_id=context.runtime_configuration.tool_policy_id,
                capability_activation_id=context.runtime_configuration.capability_activation_id,
                configuration_bundle_hash=context.runtime_configuration.bundle_hash,
                validation_status="validated",
                validation_hash=plan.integrity_hash,
                replan_reason_code=plan.replan_reason_code,
            )
        )
        run.validated_plan_id = plan.plan_id
        run.runtime_configuration_bundle_hash = context.runtime_configuration.bundle_hash
        await self._session.flush()
        return plan


# 1. 输入：调用方传入的 plan_id、plan_version、turn_intents、steps、parent_plan_id、configuration_hash。
# 2. 逻辑：生成后续执行所需的计划，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _plan_hash(
    *,
    plan_id: UUID,
    plan_version: int,
    turn_intents: tuple[object, ...],
    steps: tuple[ValidatedPlanStep, ...],
    parent_plan_id: UUID | None,
    configuration_hash: str,
) -> str:
    payload = {
        "plan_id": str(plan_id),
        "plan_version": plan_version,
        "turn_intents": [str(intent) for intent in turn_intents],
        "steps": [
            {"id": str(step.step_id), "sequence": step.sequence, "node": step.node.value,
             "reason": step.reason_code.value}
            for step in steps
        ],
        "parent_plan_id": str(parent_plan_id) if parent_plan_id else None,
        "configuration_hash": configuration_hash,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


# 1. 输入：调用方传入的 plan、configuration_hash。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _validated_plan_hash(*, plan: ValidatedExecutionPlan, configuration_hash: str) -> str:
    payload = {
        "plan_id": str(plan.plan_id),
        "plan_version": plan.plan_version,
        "turn_intents": [intent.value for intent in plan.turn_intents],
        "steps": [
            {
                "step_id": str(step.step_id),
                "sequence": step.sequence,
                "node": step.node.value,
                "reason_code": step.reason_code.value,
                "required_capabilities": sorted(step.required_capabilities),
            }
            for step in plan.steps
        ],
        "parent_plan_id": str(plan.parent_plan_id) if plan.parent_plan_id else None,
        "replan_reason_code": plan.replan_reason_code,
        "graph_config_version": plan.graph_config_version,
        "configuration_hash": configuration_hash,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
