"""Capacity decisions that never evict experience or relax privacy rules automatically."""

from pydantic import BaseModel, ConfigDict, Field


class ExperienceCapacityDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed: bool
    reason_code: str
    active_count: int = Field(ge=0)
    quota: int = Field(ge=0)


# 1. 输入：调用方传入的 active_count、quota。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceCapacityDecision；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def evaluate_capacity(*, active_count: int, quota: int) -> ExperienceCapacityDecision:
    if active_count < 0 or quota < 0:
        raise ValueError("capacity counts cannot be negative")
    if active_count >= quota:
        return ExperienceCapacityDecision(
            allowed=False,
            reason_code="capacity_deferred",
            active_count=active_count,
            quota=quota,
        )
    return ExperienceCapacityDecision(
        allowed=True,
        reason_code="capacity_available",
        active_count=active_count,
        quota=quota,
    )
