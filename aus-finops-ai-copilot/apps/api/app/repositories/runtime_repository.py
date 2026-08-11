"""Tenant-scoped Run persistence using optimistic compare-and-swap updates."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from packages.schemas.runtime_types import RunStatus
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.runtime import AgentRun

type JsonValue = str | int | float | bool | None | datetime
_MUTABLE_RUN_FIELDS = frozenset(
    {
        "current_node",
        "lease_owner",
        "lease_expires_at",
        "heartbeat_at",
        "error_code",
        "error_details_ref",
        "started_at",
        "completed_at",
    }
)


class RunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, *, tenant_id: UUID, run_id: UUID) -> AgentRun | None:
        return (
            await self.session.execute(
                select(AgentRun).where(AgentRun.tenant_id == tenant_id, AgentRun.run_id == run_id)
            )
        ).scalar_one_or_none()

    async def compare_and_swap_status(
        self,
        *,
        tenant_id: UUID,
        run_id: UUID,
        expected_version: int,
        current_status: RunStatus,
        target_status: RunStatus,
        values: Mapping[str, JsonValue],
    ) -> AgentRun | None:
        unsupported = values.keys() - _MUTABLE_RUN_FIELDS
        if unsupported:
            raise ValueError(f"unsupported_run_update_fields:{','.join(sorted(unsupported))}")
        result = await self.session.execute(
            update(AgentRun)
            .where(
                AgentRun.tenant_id == tenant_id,
                AgentRun.run_id == run_id,
                AgentRun.version == expected_version,
                AgentRun.status == current_status.value,
            )
            .values(**values, status=target_status.value, version=expected_version + 1)
            .returning(AgentRun)
        )
        return result.scalar_one_or_none()
