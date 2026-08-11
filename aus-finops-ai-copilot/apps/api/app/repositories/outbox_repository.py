"""Dispatcher-only leasing for durable Outbox events."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from packages.schemas.runtime_types import OutboxStatus
from sqlalchemy import and_, func, or_, select, update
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
            event.version += 1
        await self.session.flush()
        return events

    async def mark_dispatched(
        self,
        *,
        event_id: object,
        dispatcher_id: str,
        expected_version: int,
        now: datetime,
    ) -> bool:
        return await self._update_leased_event(
            event_id=event_id,
            dispatcher_id=dispatcher_id,
            expected_version=expected_version,
            values={
                "status": OutboxStatus.DISPATCHED.value,
                "dispatched_at": now,
                "lease_owner": None,
                "lease_expires_at": None,
                "last_error_code": None,
            },
        )

    async def reschedule_after_broker_failure(
        self,
        *,
        event_id: object,
        dispatcher_id: str,
        expected_version: int,
        available_at: datetime,
    ) -> bool:
        return await self._update_leased_event(
            event_id=event_id,
            dispatcher_id=dispatcher_id,
            expected_version=expected_version,
            values={
                "status": OutboxStatus.PENDING.value,
                "available_at": available_at,
                "lease_owner": None,
                "lease_expires_at": None,
                "last_error_code": "broker_send_failed",
            },
        )

    async def dead_letter_unknown_event(
        self,
        *,
        event_id: object,
        dispatcher_id: str,
        expected_version: int,
    ) -> bool:
        return await self._update_leased_event(
            event_id=event_id,
            dispatcher_id=dispatcher_id,
            expected_version=expected_version,
            values={
                "status": OutboxStatus.DEAD_LETTER.value,
                "lease_owner": None,
                "lease_expires_at": None,
                "last_error_code": "unsupported_outbox_event_type",
            },
        )

    async def _update_leased_event(
        self,
        *,
        event_id: object,
        dispatcher_id: str,
        expected_version: int,
        values: dict[str, object],
    ) -> bool:
        result = await self.session.execute(
            update(OutboxEvent)
            .where(
                OutboxEvent.outbox_event_id == event_id,
                OutboxEvent.status == OutboxStatus.LEASED.value,
                OutboxEvent.lease_owner == dispatcher_id,
                OutboxEvent.version == expected_version,
            )
            .values(**values, version=expected_version + 1)
        )
        return result.rowcount == 1
