"""Closed lifecycle transitions for immutable experience versions."""

from packages.schemas.experience import ExperienceLifecycleStatus, ExperienceTransition


class ExperienceTransitionError(ValueError):
    pass


_TRANSITIONS: dict[ExperienceLifecycleStatus, frozenset[ExperienceLifecycleStatus]] = {
    ExperienceLifecycleStatus.CANDIDATE_GENERATION_PENDING: frozenset(
        {ExperienceLifecycleStatus.SANITIZING, ExperienceLifecycleStatus.GENERATION_FAILED}
    ),
    ExperienceLifecycleStatus.SANITIZING: frozenset(
        {
            ExperienceLifecycleStatus.PRIVACY_REVIEW_PENDING,
            ExperienceLifecycleStatus.GENERATION_FAILED,
            ExperienceLifecycleStatus.HIGH_RISK_EXCLUDED,
        }
    ),
    ExperienceLifecycleStatus.PRIVACY_REVIEW_PENDING: frozenset(
        {ExperienceLifecycleStatus.KNOWLEDGE_REVIEW_PENDING, ExperienceLifecycleStatus.PRIVACY_REJECTED}
    ),
    ExperienceLifecycleStatus.KNOWLEDGE_REVIEW_PENDING: frozenset(
        {ExperienceLifecycleStatus.INDEXING_PENDING, ExperienceLifecycleStatus.KNOWLEDGE_REJECTED}
    ),
    ExperienceLifecycleStatus.INDEXING_PENDING: frozenset(
        {ExperienceLifecycleStatus.PUBLISHED, ExperienceLifecycleStatus.INDEXING_FAILED}
    ),
    ExperienceLifecycleStatus.PUBLISHED: frozenset(
        {
            ExperienceLifecycleStatus.SUSPENDED,
            ExperienceLifecycleStatus.WITHDRAWN,
            ExperienceLifecycleStatus.SUPERSEDED,
            ExperienceLifecycleStatus.EXPIRED,
        }
    ),
    ExperienceLifecycleStatus.CAPACITY_DEFERRED: frozenset(
        {ExperienceLifecycleStatus.INDEXING_PENDING, ExperienceLifecycleStatus.WITHDRAWN}
    ),
}


# 1. 输入：调用方传入的 source、target、reason_code。
# 2. 逻辑：校验并执行状态迁移，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceTransition；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def transition_experience(
    source: ExperienceLifecycleStatus,
    target: ExperienceLifecycleStatus,
    *,
    reason_code: str,
) -> ExperienceTransition:
    if target not in _TRANSITIONS.get(source, frozenset()):
        raise ExperienceTransitionError(f"transition {source.value} -> {target.value} is not allowed")
    return ExperienceTransition(allowed=True, source=source, target=target, reason_code=reason_code)
