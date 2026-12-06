"""LangGraph checkpoint state restricted to durable references and process counters."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.agent_types import AgentNodeId
from packages.schemas.runtime_state import (
    DomainObjectRef,
    DomainObjectType,
    RuntimeInterruptRef,
    TurnType,
)

_FORBIDDEN_STATE_KEY_PARTS = frozenset(
    {
        "rawquery",
        "rewrittenquery",
        "messagetext",
        "prompttext",
        "sourcetext",
        "policytext",
        "drafttext",
        "toolresult",
        "toolarguments",
        "embeddingvector",
        "vector",
        "secret",
        "hiddenreasoning",
        "chainofthought",
        "metadata",
        "payload",
        "output",
    }
)

_STATE_KEYS = frozenset(
    {
        "schema_version",
        "run_id",
        "turn_id",
        "conversation_id",
        "tenant_id",
        "case_id",
        "triggering_actor_id",
        "turn_request_message_id",
        "turn_type",
        "runtime_configuration_ref",
        "validated_plan_ref",
        "plan_step_index",
        "current_node_id",
        "completed_node_ids",
        "domain_refs",
        "budget_snapshot_ref",
        "context_manifest_refs",
        "interrupt_ref",
        "replan_count",
        "draft_repair_count",
        "last_business_event_id",
    }
)


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _normalized_key(value: object) -> str:
    return "".join(character for character in str(value).lower() if character.isalnum())


# 1. 输入：调用方传入的 value、is_root。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _reject_unsafe_state_input(value: object, *, is_root: bool = False) -> None:
    if isinstance(value, dict):
        for key, nested_value in value.items():
            normalized_key = _normalized_key(key)
            if any(part in normalized_key for part in _FORBIDDEN_STATE_KEY_PARTS):
                raise ValueError("AgentGraphState is reference-only and cannot contain raw content")
            if is_root and key not in _STATE_KEYS:
                raise ValueError("AgentGraphState is reference-only and cannot contain arbitrary dictionaries")
            _reject_unsafe_state_input(nested_value)
    elif isinstance(value, (list, tuple)):
        for nested_value in value:
            _reject_unsafe_state_input(nested_value)


class AgentGraphState(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["2"]
    run_id: UUID
    turn_id: UUID
    conversation_id: UUID
    tenant_id: UUID
    case_id: UUID
    triggering_actor_id: UUID
    turn_request_message_id: UUID
    turn_type: TurnType
    runtime_configuration_ref: DomainObjectRef
    validated_plan_ref: DomainObjectRef | None = None
    plan_step_index: int = Field(default=0, ge=0)
    current_node_id: AgentNodeId | None = None
    completed_node_ids: tuple[AgentNodeId, ...] = Field(default_factory=tuple)
    domain_refs: tuple[DomainObjectRef, ...] = Field(default_factory=tuple)
    budget_snapshot_ref: DomainObjectRef
    context_manifest_refs: tuple[DomainObjectRef, ...] = Field(default_factory=tuple)
    interrupt_ref: RuntimeInterruptRef | None = None
    replan_count: int = Field(default=0, ge=0)
    draft_repair_count: int = Field(default=0, ge=0, le=2)
    last_business_event_id: int | None = Field(default=None, ge=1)

    # 1. 输入：调用方传入的 cls、value。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 AgentGraphState 所属的业务约束。
    # 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="before")
    @classmethod
    def rejects_raw_or_arbitrary_state(cls, value: object) -> object:
        _reject_unsafe_state_input(value, is_root=True)
        return value

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 AgentGraphState 所属的业务约束。
    # 3. 输出：返回签名约定的 'AgentGraphState'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def references_have_expected_roles(self) -> "AgentGraphState":
        if self.runtime_configuration_ref.object_type is not DomainObjectType.RUNTIME_CONFIGURATION:
            raise ValueError("runtime configuration must be a runtime_configuration reference")
        if self.validated_plan_ref and (
            self.validated_plan_ref.object_type is not DomainObjectType.VALIDATED_EXECUTION_PLAN
        ):
            raise ValueError("validated plan must be a validated_execution_plan reference")
        if self.budget_snapshot_ref.object_type is not DomainObjectType.BUDGET_SNAPSHOT:
            raise ValueError("budget snapshot must be a budget_snapshot reference")
        if any(ref.object_type is not DomainObjectType.CONTEXT_MANIFEST for ref in self.context_manifest_refs):
            raise ValueError("context manifests must be context_manifest references")
        return self
