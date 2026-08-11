"""Deterministic runtime state-machine contract tests."""

from __future__ import annotations

import pytest
from app.domain.runtime.state_machines import (
    InvalidInterruptTransition,
    InvalidOutboxTransition,
    InvalidRunTransition,
    InvalidTurnTransition,
    require_interrupt_transition,
    require_outbox_transition,
    require_run_transition,
    require_turn_transition,
)
from packages.schemas.runtime_types import InterruptStatus, OutboxStatus, RunStatus, TurnStatus


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (RunStatus.QUEUED, RunStatus.LEASED),
        (RunStatus.LEASED, RunStatus.RUNNING),
        (RunStatus.RUNNING, RunStatus.INTERRUPTED),
        (RunStatus.INTERRUPTED, RunStatus.AWAITING_HUMAN),
        (RunStatus.AWAITING_HUMAN, RunStatus.QUEUED),
        (RunStatus.RUNNING, RunStatus.CANCELLING),
        (RunStatus.CANCELLING, RunStatus.CANCELLED),
    ],
)
def test_allowed_run_transitions(current: RunStatus, target: RunStatus) -> None:
    require_run_transition(current=current, target=target)


@pytest.mark.parametrize(
    "current",
    [
        RunStatus.COMPLETED,
        RunStatus.FAILED,
        RunStatus.CANCELLED,
        RunStatus.RESOURCE_LIMIT_REACHED,
    ],
)
def test_terminal_run_cannot_transition(current: RunStatus) -> None:
    with pytest.raises(InvalidRunTransition):
        require_run_transition(current=current, target=RunStatus.RUNNING)


def test_recovery_transition_requires_expired_lease_and_watchdog_authority() -> None:
    with pytest.raises(InvalidRunTransition):
        require_run_transition(current=RunStatus.RUNNING, target=RunStatus.QUEUED)

    require_run_transition(
        current=RunStatus.RUNNING,
        target=RunStatus.QUEUED,
        reason="worker_crash_recovery",
        watchdog_authorized=True,
        lease_expired=True,
    )


def test_turn_technical_retry_requires_conversation_lock() -> None:
    with pytest.raises(InvalidTurnTransition):
        require_turn_transition(current=TurnStatus.FAILED, target=TurnStatus.ACCEPTED)

    require_turn_transition(
        current=TurnStatus.FAILED,
        target=TurnStatus.ACCEPTED,
        reason="technical_retry_reacquire",
        conversation_locked=True,
    )


def test_illegal_turn_outbox_and_interrupt_edges_are_rejected() -> None:
    with pytest.raises(InvalidTurnTransition):
        require_turn_transition(current=TurnStatus.COMPLETED, target=TurnStatus.RUNNING)
    with pytest.raises(InvalidOutboxTransition):
        require_outbox_transition(current=OutboxStatus.DISPATCHED, target=OutboxStatus.PENDING)
    with pytest.raises(InvalidInterruptTransition):
        require_interrupt_transition(current=InterruptStatus.RESOLVED, target=InterruptStatus.OPEN)
