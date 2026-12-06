"""Classifies an expired Run lease without guessing retry behaviour."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from apps.api.app.models.conversation import AgentRunStatus
from packages.runtime.checkpoints import CheckpointSummary
from packages.runtime.watchdog import RecoveryRun


class RecoveryDecision(StrEnum):
    REDISPATCH_SAME_RUN = "redispatch_same_run"
    CANCEL_SAFELY = "cancel_safely"
    FAIL_UNRECOVERABLE = "fail_unrecoverable"
    WAIT_FOR_ACTIVE_LEASE = "wait_for_active_lease"


class RecoveryPolicy:
    # 1. 输入：调用方传入的 self、run、checkpoint、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 RecoveryPolicy 所属的业务约束。
    # 3. 输出：返回签名约定的 RecoveryDecision；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def decide(
        self, *, run: RecoveryRun, checkpoint: CheckpointSummary | None, now: datetime
    ) -> RecoveryDecision:
        if run.status in {
            AgentRunStatus.COMPLETED,
            AgentRunStatus.FAILED,
            AgentRunStatus.CANCELLED,
            AgentRunStatus.RESOURCE_LIMIT_REACHED,
            AgentRunStatus.AWAITING_HUMAN,
        }:
            return RecoveryDecision.WAIT_FOR_ACTIVE_LEASE
        if run.lease_expires_at is not None and run.lease_expires_at > now:
            return RecoveryDecision.WAIT_FOR_ACTIVE_LEASE
        if run.status == AgentRunStatus.CANCELLING:
            return RecoveryDecision.CANCEL_SAFELY
        if checkpoint is not None and checkpoint.has_incomplete_non_idempotent_operation:
            return RecoveryDecision.FAIL_UNRECOVERABLE
        if run.status in {AgentRunStatus.LEASED, AgentRunStatus.RUNNING}:
            return RecoveryDecision.REDISPATCH_SAME_RUN
        return RecoveryDecision.WAIT_FOR_ACTIVE_LEASE
