"""Code-owned, bounded validation of Supervisor plan proposals."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID, uuid4

from packages.agent_graph.input_types import InputRouterFeatures, TurnRequestKind
from packages.agent_harness.capability_gate import AgentCapability, CapabilitySnapshot
from packages.schemas.agent_output_types import SupervisorPlanProposal
from packages.schemas.agent_types import (
    AgentNodeId,
    PlanReasonCode,
    TurnIntent,
    ValidatedExecutionPlan,
    ValidatedPlanStep,
)


class PlanProposalRejected(ValueError):
    """A model proposal diverged from the fixed deterministic graph policy."""


class PlanCapabilityUnavailable(RuntimeError):
    """A mandatory node cannot be skipped because its capability is inactive."""

    # 1. 输入：调用方传入的 self、missing。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 PlanCapabilityUnavailable 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, missing: frozenset[AgentCapability]) -> None:
        super().__init__("required execution-plan capability is inactive")
        self.missing = missing

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 PlanCapabilityUnavailable 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @property
    def blocker_codes(self) -> tuple[str, ...]:
        return tuple(f"{capability.value}_inactive" for capability in sorted(self.missing))


class ExecutionPlanValidator:
    """Accept only one static node path for a router feature set and capability snapshot."""

    # 1. 输入：调用方传入的 self、proposal、features、capabilities、graph_config_version。
    # 2. 逻辑：验证输入和业务约束，并遵守 ExecutionPlanValidator 所属的业务约束。
    # 3. 输出：返回签名约定的 ValidatedExecutionPlan；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def validate(
        self,
        *,
        proposal: SupervisorPlanProposal,
        features: InputRouterFeatures,
        capabilities: CapabilitySnapshot,
        graph_config_version: str,
    ) -> ValidatedExecutionPlan:
        expected_nodes, expected_intents, reason_codes = _expected_plan(features)
        if (
            proposal.turn_intents != expected_intents
            or proposal.proposed_nodes != expected_nodes
            or proposal.reason_codes != reason_codes
        ):
            raise PlanProposalRejected("Supervisor proposal does not match the code-owned path")
        expected_capabilities = frozenset(
            capability for node in expected_nodes for capability in _NODE_CAPABILITIES[node]
        )
        missing = expected_capabilities.difference(capabilities.active)
        if missing:
            raise PlanCapabilityUnavailable(frozenset(missing))
        plan_id = uuid4()
        steps = tuple(
            ValidatedPlanStep(
                step_id=uuid4(),
                sequence=index,
                node=node,
                reason_code=reason,
                required_capabilities=frozenset(capability.value for capability in _NODE_CAPABILITIES[node]),
            )
            for index, (node, reason) in enumerate(zip(expected_nodes, reason_codes, strict=True), start=1)
        )
        integrity_hash = _integrity_hash(
            plan_id=plan_id,
            intents=expected_intents,
            steps=steps,
            graph_config_version=graph_config_version,
            capability_snapshot_hash=capabilities.snapshot_hash,
        )
        return ValidatedExecutionPlan(
            plan_id=plan_id,
            plan_version=1,
            turn_intents=expected_intents,
            steps=steps,
            requires_human_review=proposal.requires_human_review,
            graph_config_version=graph_config_version,
            integrity_hash=integrity_hash,
        )


_NODE_CAPABILITIES: dict[AgentNodeId, frozenset[AgentCapability]] = {
    AgentNodeId.SUPERVISOR: frozenset({AgentCapability.PLAN05_HARNESS}),
    AgentNodeId.CASE_FACTS: frozenset({AgentCapability.FACTS_DOMAIN}),
    AgentNodeId.POLICY: frozenset({AgentCapability.POLICY_DOMAIN}),
    AgentNodeId.CASE_QA: frozenset({AgentCapability.PLAN05_HARNESS}),
    AgentNodeId.DRAFT: frozenset({AgentCapability.DRAFT_DOMAIN, AgentCapability.CITATION_DOMAIN}),
    AgentNodeId.COMPLIANCE: frozenset({AgentCapability.COMPLIANCE_DOMAIN}),
}


# 1. 输入：调用方传入的 features。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[tuple[AgentNodeId, ...], tuple[TurnIntent, ...], tuple[PlanReasonCode, ...]]；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _expected_plan(
    features: InputRouterFeatures,
) -> tuple[tuple[AgentNodeId, ...], tuple[TurnIntent, ...], tuple[PlanReasonCode, ...]]:
    kind = features.request_kind
    if kind is TurnRequestKind.INITIAL_COMMAND:
        return _with_reasons(
            (AgentNodeId.CASE_FACTS, AgentNodeId.POLICY, AgentNodeId.DRAFT, AgentNodeId.COMPLIANCE),
            features.candidate_intents,
            (
                PlanReasonCode.INITIAL_FACT_SCAN,
                PlanReasonCode.POLICY_ANALYSIS_REQUIRED,
                PlanReasonCode.REVISION_REQUEST,
                PlanReasonCode.DRAFT_CHANGED,
            ),
        )
    if kind is TurnRequestKind.QUESTION:
        return _with_reasons(
            (AgentNodeId.CASE_QA,), features.candidate_intents, (PlanReasonCode.QUESTION_PRESENT,)
        )
    if kind is TurnRequestKind.REVISION:
        return _with_reasons(
            (AgentNodeId.DRAFT, AgentNodeId.COMPLIANCE),
            features.candidate_intents,
            (PlanReasonCode.REVISION_REQUEST, PlanReasonCode.DRAFT_CHANGED),
        )
    if kind is TurnRequestKind.MANUAL_EDIT:
        return _with_reasons(
            (AgentNodeId.COMPLIANCE,),
            features.candidate_intents,
            (PlanReasonCode.DRAFT_CHANGED,),
        )
    if kind is TurnRequestKind.FACT_CLAIM:
        return _with_reasons(
            (AgentNodeId.CASE_FACTS, AgentNodeId.POLICY, AgentNodeId.DRAFT, AgentNodeId.COMPLIANCE),
            features.candidate_intents,
            (
                PlanReasonCode.FACT_CLAIM_PRESENT,
                PlanReasonCode.POLICY_ANALYSIS_REQUIRED,
                PlanReasonCode.REVISION_REQUEST,
                PlanReasonCode.DRAFT_CHANGED,
            ),
        )
    if kind is TurnRequestKind.MIXED:
        return _with_reasons(
            (
                AgentNodeId.CASE_FACTS,
                AgentNodeId.POLICY,
                AgentNodeId.DRAFT,
                AgentNodeId.COMPLIANCE,
                AgentNodeId.CASE_QA,
            ),
            features.candidate_intents,
            (
                PlanReasonCode.FACT_CLAIM_PRESENT,
                PlanReasonCode.POLICY_ANALYSIS_REQUIRED,
                PlanReasonCode.REVISION_REQUEST,
                PlanReasonCode.DRAFT_CHANGED,
                PlanReasonCode.QUESTION_PRESENT,
            ),
        )
    raise PlanProposalRejected("unrecognized input router request kind")


# 1. 输入：调用方传入的 nodes、intents、reasons。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[tuple[AgentNodeId, ...], tuple[TurnIntent, ...], tuple[PlanReasonCode, ...]]；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _with_reasons(
    nodes: tuple[AgentNodeId, ...],
    intents: tuple[TurnIntent, ...],
    reasons: tuple[PlanReasonCode, ...],
) -> tuple[tuple[AgentNodeId, ...], tuple[TurnIntent, ...], tuple[PlanReasonCode, ...]]:
    if len(nodes) != len(reasons):
        raise AssertionError("fixed graph policy has an invalid path")
    return nodes, intents, reasons


# 1. 输入：调用方传入的 plan_id、intents、steps、graph_config_version、capability_snapshot_hash。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _integrity_hash(
    *,
    plan_id: UUID,
    intents: tuple[TurnIntent, ...],
    steps: tuple[ValidatedPlanStep, ...],
    graph_config_version: str,
    capability_snapshot_hash: str,
) -> str:
    payload = {
        "plan_id": str(plan_id),
        "intents": [intent.value for intent in intents],
        "steps": [
            {
                "step_id": str(step.step_id),
                "sequence": step.sequence,
                "node": step.node.value,
                "reason_code": step.reason_code.value,
                "capabilities": sorted(step.required_capabilities),
            }
            for step in steps
        ],
        "graph_config_version": graph_config_version,
        "capability_snapshot_hash": capability_snapshot_hash,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()
