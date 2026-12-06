"""Strict, reference-safe contracts for the six Agent workflow."""

from collections.abc import Sequence
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AgentName(StrEnum):
    SUPERVISOR = "supervisor"
    CASE_FACTS = "case_facts"
    POLICY = "policy"
    CASE_QA = "case_qa"
    DRAFT = "draft"
    COMPLIANCE = "compliance"


class AgentNodeId(StrEnum):
    SUPERVISOR = "supervisor"
    CASE_FACTS = "case_facts"
    POLICY = "policy"
    CASE_QA = "case_qa"
    DRAFT = "draft"
    COMPLIANCE = "compliance"
    AWAIT_HUMAN = "await_human"
    FINALIZE = "finalize"


AGENT_NODE_IDS = frozenset(
    {
        AgentNodeId.SUPERVISOR,
        AgentNodeId.CASE_FACTS,
        AgentNodeId.POLICY,
        AgentNodeId.CASE_QA,
        AgentNodeId.DRAFT,
        AgentNodeId.COMPLIANCE,
    }
)

MAX_DRAFT_REPAIR_ROUNDS = 2


class TurnIntent(StrEnum):
    INITIAL_ANALYSIS = "initial_analysis"
    NEW_FACT_CLAIM = "new_fact_claim"
    POLICY_QUESTION = "policy_question"
    CASE_QUESTION = "case_question"
    DRAFT_REVISION = "draft_revision"
    MANUAL_EDIT_VALIDATION = "manual_draft_validation"


class PlanReasonCode(StrEnum):
    INITIAL_FACT_SCAN = "initial_fact_scan"
    FACT_CLAIM_PRESENT = "fact_claim_present"
    POLICY_ANALYSIS_REQUIRED = "policy_analysis_required"
    QUESTION_PRESENT = "question_present"
    REVISION_REQUEST = "revision_request"
    DRAFT_CHANGED = "draft_changed"
    COMPLIANCE_REPAIR = "compliance_repair"
    UNRESOLVED_GAP = "unresolved_gap"


# 1. 输入：调用方传入的 nodes、reason_codes、subject。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def validate_draft_compliance_repair_chain(
    *,
    nodes: Sequence[AgentNodeId],
    reason_codes: Sequence[PlanReasonCode],
    subject: str,
) -> None:
    """Enforce bounded Draft/Compliance repair without restricting other repeated Agents."""

    draft_indices = [index for index, node in enumerate(nodes) if node is AgentNodeId.DRAFT]
    if len(draft_indices) > 1 + MAX_DRAFT_REPAIR_ROUNDS:
        raise ValueError(
            f"a {subject} can contain one draft and at most {MAX_DRAFT_REPAIR_ROUNDS} repair drafts"
        )
    for repair_round, draft_index in enumerate(draft_indices):
        next_index = draft_index + 1
        if next_index == len(nodes) or nodes[next_index] is not AgentNodeId.COMPLIANCE:
            raise ValueError("each draft step must be immediately followed by compliance")
        if reason_codes[next_index] is not PlanReasonCode.DRAFT_CHANGED:
            raise ValueError("compliance immediately following draft must use draft_changed")
        if repair_round == 0:
            if reason_codes[draft_index] is PlanReasonCode.COMPLIANCE_REPAIR:
                raise ValueError("the first draft step cannot be a compliance repair")
            continue
        if nodes[draft_index - 1] is not AgentNodeId.COMPLIANCE:
            raise ValueError("a repair draft must immediately follow compliance")
        if reason_codes[draft_index] is not PlanReasonCode.COMPLIANCE_REPAIR:
            raise ValueError("a repair draft must use compliance_repair")


class AgentResultStatus(StrEnum):
    COMPLETED = "completed"
    GAP = "gap"
    REQUIRES_HUMAN = "requires_human"
    CAPABILITY_NOT_ACTIVE = "capability_not_active"
    CANCELLED = "cancelled"
    RESOURCE_LIMIT_REACHED = "resource_limit_reached"
    FAILED = "failed"


class ValidatedPlanStep(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    step_id: UUID
    sequence: int = Field(ge=1)
    node: AgentNodeId
    reason_code: PlanReasonCode
    required_capabilities: frozenset[str] = Field(default_factory=frozenset)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 ValidatedPlanStep 所属的业务约束。
    # 3. 输出：返回签名约定的 'ValidatedPlanStep'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def is_an_agent_node(self) -> "ValidatedPlanStep":
        if self.node not in AGENT_NODE_IDS:
            raise ValueError("validated plans can contain only six Agent nodes")
        return self


class ValidatedExecutionPlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    plan_id: UUID
    plan_version: int = Field(ge=1)
    turn_intents: tuple[TurnIntent, ...] = Field(min_length=1)
    steps: tuple[ValidatedPlanStep, ...] = Field(min_length=1)
    parent_plan_id: UUID | None = None
    replan_reason_code: str | None = None
    requires_human_review: bool
    graph_config_version: str = Field(min_length=1)
    integrity_hash: str = Field(pattern=r"^[a-f0-9]{64}$")

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 ValidatedExecutionPlan 所属的业务约束。
    # 3. 输出：返回签名约定的 'ValidatedExecutionPlan'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def is_bounded_and_routes_draft_to_compliance(self) -> "ValidatedExecutionPlan":
        sequences = tuple(step.sequence for step in self.steps)
        if sequences != tuple(range(1, len(self.steps) + 1)):
            raise ValueError("plan step sequences must be contiguous and start at one")
        if len({step.step_id for step in self.steps}) != len(self.steps):
            raise ValueError("plan step IDs must be unique")
        if self.parent_plan_id is None and self.replan_reason_code is not None:
            raise ValueError("a replan reason requires a parent plan")
        if self.parent_plan_id is not None and self.replan_reason_code is None:
            raise ValueError("a replanned plan requires a reason")
        validate_draft_compliance_repair_chain(
            nodes=tuple(step.node for step in self.steps),
            reason_codes=tuple(step.reason_code for step in self.steps),
            subject="plan",
        )
        return self


class AgentRuntimeConfigurationRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    graph_configuration_id: UUID
    prompt_bundle_id: UUID
    model_policy_id: UUID
    budget_policy_id: UUID
    context_policy_id: UUID
    tool_policy_id: UUID
    capability_activation_id: UUID
    bundle_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class TrustedRunContext(BaseModel):
    """Server-created scope passed to services and gateways, never to model-controlled input."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant_id: UUID
    case_id: UUID
    conversation_id: UUID
    turn_id: UUID
    run_id: UUID
    triggering_actor_id: UUID
    agent: AgentName
    node_id: AgentNodeId
    operation_id: UUID
    runtime_configuration: AgentRuntimeConfigurationRef

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 TrustedRunContext 所属的业务约束。
    # 3. 输出：返回签名约定的 'TrustedRunContext'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def agent_matches_node(self) -> "TrustedRunContext":
        if self.node_id.value != self.agent.value:
            raise ValueError("trusted Agent context node must match its Agent")
        return self


class AgentDomainResultRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    result_type: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    result_id: UUID
    result_version: int = Field(ge=1)
    content_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class AgentResponseRef(BaseModel):
    """Reference to an encrypted assistant message, never its plaintext body."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    message_id: UUID
    conversation_id: UUID
    turn_id: UUID
    sequence_no: int = Field(ge=1)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class AgentNodeResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: AgentName
    node_id: AgentNodeId
    status: AgentResultStatus
    domain_refs: tuple[AgentDomainResultRef, ...] = Field(default_factory=tuple)
    gap_codes: tuple[str, ...] = Field(default_factory=tuple)
    requires_human_review: bool = False
    output_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 AgentNodeResult 所属的业务约束。
    # 3. 输出：返回签名约定的 'AgentNodeResult'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def agent_matches_node(self) -> "AgentNodeResult":
        if self.agent.value != self.node_id.value:
            raise ValueError("Agent result node must match its Agent")
        return self


class TurnResultEnvelope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    turn_id: UUID
    modification_result_ref: AgentDomainResultRef | None = None
    answer_result_ref: AgentDomainResultRef | None = None
    gap_codes: tuple[str, ...] = Field(default_factory=tuple)
    runtime_configuration_hash: str = Field(pattern=r"^[a-f0-9]{64}$")

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 TurnResultEnvelope 所属的业务约束。
    # 3. 输出：返回签名约定的 'TurnResultEnvelope'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def has_a_user_visible_result(self) -> "TurnResultEnvelope":
        if self.modification_result_ref is None and self.answer_result_ref is None:
            raise ValueError("turn result requires modification or answer reference")
        return self
