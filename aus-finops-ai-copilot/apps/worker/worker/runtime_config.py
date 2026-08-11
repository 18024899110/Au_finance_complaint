"""Explicit local configuration for the Outbox Dispatcher process.

The process remains disabled when its timing values are absent. Plan 02 Task 16 replaces
these development inputs with an approved, versioned reliability configuration.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


class RuntimeConfigurationError(ValueError):
    """Raised when a required runtime-process setting is not configured."""


@dataclass(frozen=True, slots=True)
class OutboxDispatcherConfig:
    dispatcher_id: str
    batch_size: int
    lease_seconds: int
    retry_delay_seconds: int
    poll_seconds: int

    @classmethod
    def from_environment(cls) -> OutboxDispatcherConfig:
        return cls(
            dispatcher_id=_required("OUTBOX_DISPATCHER_ID"),
            batch_size=_positive_integer("OUTBOX_BATCH_SIZE"),
            lease_seconds=_positive_integer("OUTBOX_LEASE_SECONDS"),
            retry_delay_seconds=_positive_integer("OUTBOX_RETRY_DELAY_SECONDS"),
            poll_seconds=_positive_integer("OUTBOX_POLL_SECONDS"),
        )


def _required(name: str) -> str:
    value = os.environ.get(name)
    if value is None or not value.strip():
        raise RuntimeConfigurationError(f"missing_{name.lower()}")
    return value


def _positive_integer(name: str) -> int:
    value = _required(name)
    try:
        parsed = int(value)
    except ValueError as exc:
        raise RuntimeConfigurationError(f"invalid_{name.lower()}") from exc
    if parsed <= 0:
        raise RuntimeConfigurationError(f"invalid_{name.lower()}")
    return parsed
