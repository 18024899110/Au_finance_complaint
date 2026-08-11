"""Dispatcher-only leasing for durable Outbox events."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from packages.schemas.runtime_types import OutboxStatus
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.runtime import OutboxEvent


class OutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def lease_batch(
        self,
        *,
        dispatcher_id: str,
        now: datetime,
        lease_until: datetime,
        batch_size: int,
    ) -> Sequence[OutboxEvent]:
        if batch_size <= 0:
            return ()
        eligible = or_(
            OutboxEvent.status == OutboxStatus.PENDING.value,
            and_(OutboxEvent.status == OutboxStatus.LEASED.value, OutboxEvent.lease_expires_at < now),
        )
        ranked = (
            select(
                OutboxEvent.outbox_event_id,
                func.row_number()
                .over(
                    partition_by=OutboxEvent.tenant_id,
                    order_by=(OutboxEvent.available_at, OutboxEvent.outbox_event_id),
                )
                .label("tenant_rank"),
            )
            .where(eligible, OutboxEvent.available_at <= now)
            .cte("ranked_outbox")
        )
        rows = await self.session.execute(
            select(OutboxEvent)
            .join(ranked, ranked.c.outbox_event_id == OutboxEvent.outbox_event_id)
            .order_by(ranked.c.tenant_rank, OutboxEvent.available_at, OutboxEvent.outbox_event_id)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
        events = list(rows.scalars())
        for event in events:
            event.status = OutboxStatus.LEASED.value
            event.lease_owner = dispatcher_id
            event.lease_expires_at = lease_until
            event.dispatch_attempts += 1
        await self.session.flush()
        return events
