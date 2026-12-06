from datetime import UTC, datetime, timedelta
from uuid import uuid4

from apps.api.app.models.conversation import AgentRun, AgentRunStatus
from apps.worker.worker.runtime.recovery_policy import (
    CheckpointSummary,
    RecoveryDecision,
    RecoveryPolicy,
)

NOW = datetime(2026, 8, 16, tzinfo=UTC)


def run(status: AgentRunStatus, *, expired: bool = True) -> AgentRun:
    return AgentRun(
        tenant_id=uuid4(),
        case_id=uuid4(),
        conversation_id=uuid4(),
        turn_id=uuid4(),
        attempt_no=1,
        checkpoint_thread_id=str(uuid4()),
        status=status,
        lease_expires_at=NOW - timedelta(seconds=1) if expired else NOW + timedelta(seconds=1),
    )


def test_expired_running_run_is_redispatched_with_the_same_run_identity() -> None:
    decision = RecoveryPolicy().decide(
        run=run(AgentRunStatus.RUNNING),
        checkpoint=CheckpointSummary(checkpoint_id="cp-1", current_node_id="policy"),
        now=NOW,
    )

    assert decision is RecoveryDecision.REDISPATCH_SAME_RUN


def test_incomplete_non_idempotent_operation_fails_closed() -> None:
    decision = RecoveryPolicy().decide(
        run=run(AgentRunStatus.RUNNING),
        checkpoint=CheckpointSummary(
            checkpoint_id="cp-1",
            current_node_id="policy",
            has_incomplete_non_idempotent_operation=True,
        ),
        now=NOW,
    )

    assert decision is RecoveryDecision.FAIL_UNRECOVERABLE


def test_expired_cancelling_run_is_safely_cancelled() -> None:
    decision = RecoveryPolicy().decide(
        run=run(AgentRunStatus.CANCELLING), checkpoint=None, now=NOW
    )

    assert decision is RecoveryDecision.CANCEL_SAFELY


def test_watchdog_does_not_take_over_an_active_or_terminal_run() -> None:
    assert (
        RecoveryPolicy().decide(
            run=run(AgentRunStatus.RUNNING, expired=False), checkpoint=None, now=NOW
        )
        is RecoveryDecision.WAIT_FOR_ACTIVE_LEASE
    )
    assert (
        RecoveryPolicy().decide(run=run(AgentRunStatus.COMPLETED), checkpoint=None, now=NOW)
        is RecoveryDecision.WAIT_FOR_ACTIVE_LEASE
    )
