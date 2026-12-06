"""Closed state transitions for durable Conversation runtime records."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Final

from apps.api.app.models.conversation import AgentRunStatus, TurnStatus


class InvalidRuntimeTransition(ValueError):
    """Raised when a caller attempts an unapproved state transition."""


class TransitionReason(StrEnum):
    WORKER_CRASH_RECOVERY = "worker_crash_recovery"
    HUMAN_REVIEW_REQUESTED = "human_review_requested"
    HUMAN_REVIEW_RESOLVED = "human_review_resolved"
    COOPERATIVE_CANCELLATION = "cooperative_cancellation"
    NORMAL_COMPLETION = "normal_completion"
    UNRECOVERABLE_FAILURE = "unrecoverable_failure"
    RESOURCE_LIMIT = "resource_limit"


RUN_TRANSITIONS: Final[Mapping[AgentRunStatus, frozenset[AgentRunStatus]]] = {
    AgentRunStatus.QUEUED: frozenset({AgentRunStatus.LEASED, AgentRunStatus.CANCELLING}),
    AgentRunStatus.LEASED: frozenset(
        {
            AgentRunStatus.RUNNING,
            AgentRunStatus.CANCELLING,
            AgentRunStatus.FAILED,
            AgentRunStatus.QUEUED,
        }
    ),
    AgentRunStatus.RUNNING: frozenset(
        {
            AgentRunStatus.COMPLETED,
            AgentRunStatus.FAILED,
            AgentRunStatus.CANCELLING,
            AgentRunStatus.INTERRUPTED,
            AgentRunStatus.RESOURCE_LIMIT_REACHED,
            AgentRunStatus.QUEUED,
        }
    ),
    AgentRunStatus.CANCELLING: frozenset({AgentRunStatus.CANCELLED, AgentRunStatus.FAILED}),
    AgentRunStatus.INTERRUPTED: frozenset({AgentRunStatus.AWAITING_HUMAN, AgentRunStatus.FAILED}),
    AgentRunStatus.AWAITING_HUMAN: frozenset(
        {AgentRunStatus.QUEUED, AgentRunStatus.CANCELLING, AgentRunStatus.FAILED}
    ),
    AgentRunStatus.COMPLETED: frozenset(),
    AgentRunStatus.FAILED: frozenset(),
    AgentRunStatus.CANCELLED: frozenset(),
    AgentRunStatus.RESOURCE_LIMIT_REACHED: frozenset(),
}

TURN_TRANSITIONS: Final[Mapping[TurnStatus, frozenset[TurnStatus]]] = {
    TurnStatus.ACCEPTED: frozenset({TurnStatus.RUNNING, TurnStatus.CANCELLING, TurnStatus.FAILED}),
    TurnStatus.RUNNING: frozenset(
        {
            TurnStatus.COMPLETED,
            TurnStatus.FAILED,
            TurnStatus.CANCELLING,
            TurnStatus.RESOURCE_LIMIT_REACHED,
        }
    ),
    TurnStatus.CANCELLING: frozenset({TurnStatus.CANCELLED, TurnStatus.FAILED}),
    TurnStatus.FAILED: frozenset({TurnStatus.ACCEPTED}),
    TurnStatus.COMPLETED: frozenset(),
    TurnStatus.CANCELLED: frozenset(),
    TurnStatus.AWAITING_HUMAN: frozenset(),
    TurnStatus.RESOURCE_LIMIT_REACHED: frozenset(),
}


# 1. 输入：调用方传入的 current、target、reason。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def require_run_transition(
    *,
    current: AgentRunStatus,
    target: AgentRunStatus,
    reason: TransitionReason | None = None,
) -> None:
    if target not in RUN_TRANSITIONS[current]:
        raise InvalidRuntimeTransition(f"Run cannot transition from {current} to {target}")
    if target is AgentRunStatus.QUEUED and reason not in {
        TransitionReason.WORKER_CRASH_RECOVERY,
        TransitionReason.HUMAN_REVIEW_RESOLVED,
    }:
        raise InvalidRuntimeTransition("Only Watchdog recovery or human-review resolution can requeue a Run")


# 1. 输入：调用方传入的 current、target。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def require_turn_transition(*, current: TurnStatus, target: TurnStatus) -> None:
    if target not in TURN_TRANSITIONS[current]:
        raise InvalidRuntimeTransition(f"Turn cannot transition from {current} to {target}")
