"""Safe metadata projection of a persisted checkpoint."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CheckpointSummary:
    """Checkpoint metadata only; it never carries Case content or tool output."""

    checkpoint_id: str
    current_node_id: str | None
    has_incomplete_non_idempotent_operation: bool = False
