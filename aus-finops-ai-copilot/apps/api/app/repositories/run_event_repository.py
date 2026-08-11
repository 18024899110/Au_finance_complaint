"""Append-only, tenant-scoped access to durable business events."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.runtime import RunEvent


class RunEventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_after(
        self, *, tenant_id: UUID, run_id: UUID, after_event_id: int, limit: int
    ) -> Sequence[RunEvent]:
        result = await self.session.execute(
            select(RunEvent)
            .where(
                RunEvent.tenant_id == tenant_id,
                RunEvent.run_id == run_id,
                RunEvent.event_id > after_event_id,
            )
            .order_by(RunEvent.event_id)
            .limit(limit)
        )
        return list(result.scalars())
