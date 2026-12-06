"""Test doubles for Agent Harness boundaries.

Production admission remains fail-closed. These helpers only let unrelated runtime
tests construct already-admitted Runs without duplicating activation setup.
"""

from uuid import UUID


class ActiveCapabilityService:
    async def require_interactive_snapshot(self, *, tenant_id: UUID) -> None:
        return None
