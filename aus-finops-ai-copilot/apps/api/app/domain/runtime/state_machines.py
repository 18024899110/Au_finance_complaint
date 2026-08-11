"""Deterministic transition guards for durable runtime state."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from packages.schemas.runtime_types import InterruptStatus, OutboxStatus, RunStatus, TurnStatus


class InvalidRunTransition(ValueError):  # noqa: N818
    """Raised when a Run state edge is not authorized by the runtime state machine."""


class InvalidTurnTransition(ValueError):  # noqa: N818
    """Raised when a Turn state edge is not authorized by the runtime state machine."""


class InvalidOutboxTransition(ValueError):  # noqa: N818
    """Raised when an Outbox state edge is not authorized by the runtime state machine."""


class InvalidInterruptTransition(ValueError):  # noqa: N818
    """Raised when an interrupt state edge is not authorized by the runtime state machine."""


RUN_TRANSITIONS: Final[Mapping[RunStatus, frozenset[RunStatus]]] = {
    RunStatus.QUEUED: frozenset({RunStatus.LEASED, RunStatus.CANCELLING}),
    RunStatus.LEASED: frozenset(
        {RunStatus.RUNNING, RunStatus.CANCELLING, RunStatus.FAILED, RunStatus.QUEUED}
    ),
    RunStatus.RUNNING: frozenset(
        {
            RunStatus.COMPLETED,
            RunStatus.FAILED,
            RunStatus.CANCELLING,
            RunStatus.INTERRUPTED,
            RunStatus.RESOURCE_LIMIT_REACHED,
            RunStatus.QUEUED,
        }
    ),
    RunStatus.CANCELLING: frozenset({RunStatus.CANCELLED, RunStatus.FAILED}),
    RunStatus.INTERRUPTED: frozenset({RunStatus.AWAITING_HUMAN, RunStatus.FAILED}),
    RunStatus.AWAITING_HUMAN: frozenset({RunStatus.QUEUED, RunStatus.CANCELLING, RunStatus.FAILED}),
    RunStatus.COMPLETED: frozenset(),
    RunStatus.FAILED: frozenset(),
    RunStatus.CANCELLED: frozenset(),
    RunStatus.RESOURCE_LIMIT_REACHED: frozenset(),
}

TURN_TRANSITIONS: Final[Mapping[TurnStatus, frozenset[TurnStatus]]] = {
    TurnStatus.ACCEPTED: frozenset({TurnStatus.RUNNING, TurnStatus.CANCELLING, TurnStatus.FAILED}),
    TurnStatus.RUNNING: frozenset(
        {TurnStatus.COMPLETED, TurnStatus.FAILED, TurnStatus.CANCELLING}
    ),
    TurnStatus.CANCELLING: frozenset({TurnStatus.CANCELLED, TurnStatus.FAILED}),
    TurnStatus.FAILED: frozenset({TurnStatus.ACCEPTED}),
    TurnStatus.COMPLETED: frozenset(),
    TurnStatus.CANCELLED: frozenset(),
}

OUTBOX_TRANSITIONS: Final[Mapping[OutboxStatus, frozenset[OutboxStatus]]] = {
    OutboxStatus.PENDING: frozenset({OutboxStatus.LEASED}),
    OutboxStatus.LEASED: frozenset(
        {OutboxStatus.PENDING, OutboxStatus.DISPATCHED, OutboxStatus.DEAD_LETTER}
    ),
    OutboxStatus.DISPATCHED: frozenset(),
    OutboxStatus.DEAD_LETTER: frozenset(),
}

INTERRUPT_TRANSITIONS: Final[Mapping[InterruptStatus, frozenset[InterruptStatus]]] = {
    InterruptStatus.OPEN: frozenset(
        {InterruptStatus.RESOLVED, InterruptStatus.CANCELLED, InterruptStatus.SUPERSEDED}
    ),
    InterruptStatus.RESOLVED: frozenset(),
    InterruptStatus.CANCELLED: frozenset(),
    InterruptStatus.SUPERSEDED: frozenset(),
}


def require_run_transition(
    *,
    current: RunStatus,
    target: RunStatus,
    reason: str | None = None,
    watchdog_authorized: bool = False,
    lease_expired: bool = False,
) -> None:
    if target not in RUN_TRANSITIONS[current]:
        raise InvalidRunTransition(f"{current} cannot transition to {target}")
    if (
        target is RunStatus.QUEUED
        and current in {RunStatus.LEASED, RunStatus.RUNNING}
        and (reason != "worker_crash_recovery" or not watchdog_authorized or not lease_expired)
    ):
        raise InvalidRunTransition("crash recovery requires an expired lease and Watchdog authority")


def require_turn_transition(
    *,
    current: TurnStatus,
    target: TurnStatus,
    reason: str | None = None,
    conversation_locked: bool = False,
) -> None:
    if target not in TURN_TRANSITIONS[current]:
        raise InvalidTurnTransition(f"{current} cannot transition to {target}")
    if (
        current is TurnStatus.FAILED
        and target is TurnStatus.ACCEPTED
        and (reason != "technical_retry_reacquire" or not conversation_locked)
    ):
        raise InvalidTurnTransition("technical retry requires the Conversation row lock")


def require_outbox_transition(*, current: OutboxStatus, target: OutboxStatus) -> None:
    if target not in OUTBOX_TRANSITIONS[current]:
        raise InvalidOutboxTransition(f"{current} cannot transition to {target}")


def require_interrupt_transition(*, current: InterruptStatus, target: InterruptStatus) -> None:
    if target not in INTERRUPT_TRANSITIONS[current]:
        raise InvalidInterruptTransition(f"{current} cannot transition to {target}")
