"""Pure, deterministic budget-policy validation and accounting helpers."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from packages.schemas.budget_types import BudgetDimension, BudgetLimits, BudgetSnapshotRef


class BudgetPolicyInvalid(ValueError):
    """A policy lacks an explicit safe limit for an interactive Run."""


class BudgetCapacityUnavailable(RuntimeError):
    # 1. 输入：调用方传入的 self、snapshot、dimension。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 BudgetCapacityUnavailable 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, snapshot: BudgetSnapshotRef, dimension: BudgetDimension) -> None:
        super().__init__(f"Budget capacity is unavailable for {dimension.value}")
        self.snapshot = snapshot
        self.dimension = dimension


class AgentBudgetChargeResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    accepted: bool
    duplicate_operation: bool
    snapshot: BudgetSnapshotRef


# 1. 输入：调用方传入的 platform、tenant。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 BudgetLimits；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def effective_budget_limits(*, platform: BudgetLimits, tenant: BudgetLimits) -> BudgetLimits:
    _validate_active_limits(platform, label="platform")
    _validate_active_limits(tenant, label="tenant")
    return BudgetLimits(
        values={
            dimension: min(platform.values[dimension], tenant.values[dimension])
            for dimension in BudgetDimension
        }
    )


# 1. 输入：调用方传入的 limits。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def budget_limits_hash(limits: BudgetLimits) -> str:
    values = {dimension.value: limits.values[dimension] for dimension in BudgetDimension}
    encoded = json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


# 1. 输入：调用方传入的 account_id、version、limits、used、exhausted_dimension。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 BudgetSnapshotRef；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def snapshot_for_usage(
    *,
    account_id: UUID,
    version: int,
    limits: BudgetLimits,
    used: dict[BudgetDimension, int],
    exhausted_dimension: BudgetDimension | None = None,
) -> BudgetSnapshotRef:
    return BudgetSnapshotRef(
        budget_account_id=account_id,
        version=version,
        remaining={
            dimension: max(0, limits.values[dimension] - used[dimension])
            for dimension in BudgetDimension
        },
        exhausted_dimension=exhausted_dimension,
    )


# 1. 输入：调用方传入的 limits、label。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _validate_active_limits(limits: BudgetLimits, *, label: str) -> None:
    if any(value < 1 for value in limits.values.values()):
        raise BudgetPolicyInvalid(f"{label} limits must be explicit positive values")
    if limits.values[BudgetDimension.RETRIEVAL_ATTEMPTS] > 2:
        raise BudgetPolicyInvalid("Policy retrieval attempt limit cannot exceed two")
    if limits.values[BudgetDimension.DRAFT_REPAIRS] > 2:
        raise BudgetPolicyInvalid("Draft repair limit cannot exceed two")
