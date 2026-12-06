"""Deterministic lifecycle transitions for immutable Draft versions."""

from __future__ import annotations

from dataclasses import dataclass

from packages.schemas.compliance import DraftReviewTaskStatus
from packages.schemas.drafts import DraftLifecycleStatus


class DraftTransitionError(ValueError):
    """A requested Draft transition violates the immutable lifecycle."""


@dataclass(frozen=True, slots=True)
class DraftTransition:
    current: DraftLifecycleStatus
    target: DraftLifecycleStatus
    reason_code: str


@dataclass(frozen=True, slots=True)
class ReviewTaskTransition:
    current: DraftReviewTaskStatus
    target: DraftReviewTaskStatus
    reason_code: str


_ALLOWED_TARGETS = {
    DraftLifecycleStatus.GENERATED: frozenset({DraftLifecycleStatus.VALIDATING}),
    DraftLifecycleStatus.VALIDATING: frozenset(
        {
            DraftLifecycleStatus.PASSED,
            DraftLifecycleStatus.REQUIRES_HUMAN_REVIEW,
            DraftLifecycleStatus.BLOCKED,
        }
    ),
    DraftLifecycleStatus.REQUIRES_HUMAN_REVIEW: frozenset(
        {
            DraftLifecycleStatus.VALIDATING,
            DraftLifecycleStatus.PASSED,
            DraftLifecycleStatus.SUPERSEDED,
        }
    ),
    DraftLifecycleStatus.PASSED: frozenset(
        {DraftLifecycleStatus.APPROVAL_PENDING, DraftLifecycleStatus.SUPERSEDED}
    ),
    DraftLifecycleStatus.APPROVAL_PENDING: frozenset(
        {
            DraftLifecycleStatus.APPROVED,
            DraftLifecycleStatus.PASSED,
            DraftLifecycleStatus.BLOCKED,
            DraftLifecycleStatus.SUPERSEDED,
        }
    ),
    DraftLifecycleStatus.APPROVED: frozenset({DraftLifecycleStatus.SUPERSEDED}),
    DraftLifecycleStatus.BLOCKED: frozenset({DraftLifecycleStatus.SUPERSEDED}),
    DraftLifecycleStatus.SUPERSEDED: frozenset(),
}

_REVIEW_TASK_ALLOWED_TARGETS = {
    DraftReviewTaskStatus.OPEN: frozenset(
        {
            DraftReviewTaskStatus.ASSIGNED,
            DraftReviewTaskStatus.CANCELLED,
            DraftReviewTaskStatus.SUPERSEDED,
        }
    ),
    DraftReviewTaskStatus.ASSIGNED: frozenset(
        {
            DraftReviewTaskStatus.OPEN,
            DraftReviewTaskStatus.IN_REVIEW,
            DraftReviewTaskStatus.CANCELLED,
            DraftReviewTaskStatus.SUPERSEDED,
        }
    ),
    DraftReviewTaskStatus.IN_REVIEW: frozenset(
        {
            DraftReviewTaskStatus.ASSIGNED,
            DraftReviewTaskStatus.RESOLVED,
            DraftReviewTaskStatus.CANCELLED,
            DraftReviewTaskStatus.SUPERSEDED,
        }
    ),
    DraftReviewTaskStatus.RESOLVED: frozenset(),
    DraftReviewTaskStatus.CANCELLED: frozenset(),
    DraftReviewTaskStatus.SUPERSEDED: frozenset(),
}


# 1. 输入：调用方传入的 current、target、reason_code。
# 2. 逻辑：校验并执行状态迁移，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftTransition；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def transition_draft(
    *,
    current: DraftLifecycleStatus,
    target: DraftLifecycleStatus,
    reason_code: str,
) -> DraftTransition:
    if not reason_code.strip():
        raise DraftTransitionError("Draft transition reason_code is required")
    if current is target:
        raise DraftTransitionError("Draft transition must change state")
    if target not in _ALLOWED_TARGETS[current]:
        raise DraftTransitionError(f"Draft transition {current.value}->{target.value} is not allowed")
    return DraftTransition(current=current, target=target, reason_code=reason_code)


# 1. 输入：调用方传入的 current、target、reason_code。
# 2. 逻辑：校验并执行状态迁移，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ReviewTaskTransition；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def transition_review_task(
    *,
    current: DraftReviewTaskStatus,
    target: DraftReviewTaskStatus,
    reason_code: str,
) -> ReviewTaskTransition:
    if not reason_code.strip():
        raise DraftTransitionError("Review task transition reason_code is required")
    if current is target:
        raise DraftTransitionError("Review task transition must change state")
    if target not in _REVIEW_TASK_ALLOWED_TARGETS[current]:
        raise DraftTransitionError(
            f"Review task transition {current.value}->{target.value} is not allowed"
        )
    return ReviewTaskTransition(current=current, target=target, reason_code=reason_code)
