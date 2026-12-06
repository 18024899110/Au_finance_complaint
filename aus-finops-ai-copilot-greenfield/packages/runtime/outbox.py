"""Minimal data returned from a leased transactional Outbox event."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class LeasedOutboxEvent:
    """Routing metadata only; a dispatcher must never receive business content."""

    outbox_event_id: UUID
    event_type: str
    reference_type: str
    reference_id: UUID
    version: int
