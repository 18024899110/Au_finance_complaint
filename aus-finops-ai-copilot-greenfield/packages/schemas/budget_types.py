"""Configuration-owned budget contracts without implicit limits."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.agent_types import AgentName


class BudgetDimension(StrEnum):
    MODEL_CALLS = "model_calls"
    INPUT_TOKENS = "input_tokens"
    OUTPUT_TOKENS = "output_tokens"
    TOOL_CALLS = "tool_calls"
    GRAPH_NODES = "graph_nodes"
    RETRIEVAL_ATTEMPTS = "retrieval_attempts"
    DRAFT_REPAIRS = "draft_repairs"
    WALL_TIME_MS = "wall_time_ms"
    CONTEXT_TOKENS = "context_tokens"


class BudgetLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    values: dict[BudgetDimension, int]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 BudgetLimits 所属的业务约束。
    # 3. 输出：返回签名约定的 'BudgetLimits'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def defines_every_budget_dimension(self) -> "BudgetLimits":
        if set(self.values) != set(BudgetDimension):
            raise ValueError("budget limits must explicitly define every budget dimension")
        if any(value < 0 for value in self.values.values()):
            raise ValueError("budget limits cannot be negative")
        return self


class BudgetChargeRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    operation_id: UUID
    dimension: BudgetDimension
    amount: int = Field(ge=1)
    agent: AgentName
    node_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")


class BudgetSnapshotRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    budget_account_id: UUID
    version: int = Field(ge=1)
    remaining: dict[BudgetDimension, int]
    exhausted_dimension: BudgetDimension | None = None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 BudgetSnapshotRef 所属的业务约束。
    # 3. 输出：返回签名约定的 'BudgetSnapshotRef'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def has_complete_non_negative_budget(self) -> "BudgetSnapshotRef":
        if set(self.remaining) != set(BudgetDimension):
            raise ValueError("budget snapshot must include every budget dimension")
        if any(value < 0 for value in self.remaining.values()):
            raise ValueError("budget snapshot cannot have negative remaining values")
        return self
