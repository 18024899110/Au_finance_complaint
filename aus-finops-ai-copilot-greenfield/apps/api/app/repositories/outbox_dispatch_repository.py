"""PostgreSQL implementation of transactional Outbox dispatch state changes."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Final, cast
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.app.models.conversation import OutboxEvent, OutboxStatus
from packages.runtime.outbox import LeasedOutboxEvent

STABLE_DISPATCH_ERROR_CODES: Final[frozenset[str]] = frozenset(
    {
        "broker_send_failed",
        "broker_unavailable",
        "invalid_outbox_reference",
        "unknown_outbox_route",
    }
)


class PostgresOutboxDispatchPort:
    """Lease and transition committed Outbox events in short database transactions.

    The Dispatcher does not receive tenant identifiers or Outbox content. Tenant fairness is
    deterministic: eligible events are ranked by their per-tenant position before taking the
    bounded batch, which gives every tenant's oldest event a turn before a second event is chosen.
    """

    # 1. 输入：调用方传入的 self、session_factory。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresOutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    # 1. 输入：调用方传入的 self、dispatcher_id、now、lease_until、batch_size。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresOutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 Sequence[LeasedOutboxEvent]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lease_batch(
        self,
        *,
        dispatcher_id: str,
        now: datetime,
        lease_until: datetime,
        batch_size: int,
    ) -> Sequence[LeasedOutboxEvent]:
        if not dispatcher_id.strip():
            raise ValueError("dispatcher_id is required")
        if lease_until <= now:
            raise ValueError("lease_until must be after now")
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")

        async with self._session_factory() as session, session.begin():
            events = await self._lease_batch_in_transaction(
                session=session,
                dispatcher_id=dispatcher_id,
                now=now,
                lease_until=lease_until,
                batch_size=batch_size,
            )
            return tuple(events)

    # 1. 输入：调用方传入的 self、outbox_event_id、dispatcher_id、expected_version、now。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 PostgresOutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def mark_dispatched(
        self,
        *,
        outbox_event_id: UUID,
        dispatcher_id: str,
        expected_version: int,
        now: datetime,
    ) -> bool:
        return await self._transition_active_lease(
            outbox_event_id=outbox_event_id,
            dispatcher_id=dispatcher_id,
            expected_version=expected_version,
            now=now,
            target_status=OutboxStatus.DISPATCHED,
            error_code=None,
        )

    # 1. 输入：调用方传入的 self、outbox_event_id、dispatcher_id、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresOutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def reschedule(
        self,
        *,
        outbox_event_id: UUID,
        dispatcher_id: str,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool:
        self._require_stable_error_code(error_code)
        return await self._transition_active_lease(
            outbox_event_id=outbox_event_id,
            dispatcher_id=dispatcher_id,
            expected_version=expected_version,
            now=now,
            target_status=OutboxStatus.RETRY_PENDING,
            error_code=error_code,
        )

    # 1. 输入：调用方传入的 self、outbox_event_id、dispatcher_id、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresOutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def dead_letter(
        self,
        *,
        outbox_event_id: UUID,
        dispatcher_id: str,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool:
        self._require_stable_error_code(error_code)
        return await self._transition_active_lease(
            outbox_event_id=outbox_event_id,
            dispatcher_id=dispatcher_id,
            expected_version=expected_version,
            now=now,
            target_status=OutboxStatus.FAILED,
            error_code=error_code,
        )

    # 1. 输入：调用方传入的 self、session、dispatcher_id、now、lease_until、batch_size。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresOutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 Sequence[LeasedOutboxEvent]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lease_batch_in_transaction(
        self,
        *,
        session: AsyncSession,
        dispatcher_id: str,
        now: datetime,
        lease_until: datetime,
        batch_size: int,
    ) -> Sequence[LeasedOutboxEvent]:
        eligibility = or_(
            and_(
                OutboxEvent.status.in_((OutboxStatus.PENDING, OutboxStatus.RETRY_PENDING)),
                OutboxEvent.available_at <= now,
            ),
            and_(
                OutboxEvent.status == OutboxStatus.DISPATCHING,
                OutboxEvent.lease_expires_at <= now,
            ),
        )
        tenant_rank = func.row_number().over(
            partition_by=OutboxEvent.tenant_id,
            order_by=(OutboxEvent.created_at, OutboxEvent.outbox_event_id),
        )
        ranked = (
            select(OutboxEvent.outbox_event_id, tenant_rank.label("tenant_rank"))
            .where(eligibility)
            .subquery()
        )
        statement = (
            select(OutboxEvent)
            .join(ranked, ranked.c.outbox_event_id == OutboxEvent.outbox_event_id)
            .order_by(
                ranked.c.tenant_rank,
                OutboxEvent.tenant_id,
                OutboxEvent.created_at,
                OutboxEvent.outbox_event_id,
            )
            .limit(batch_size)
            .with_for_update(skip_locked=True, of=OutboxEvent)
        )
        events = list((await session.scalars(statement)).all())
        for event in events:
            event.status = OutboxStatus.DISPATCHING
            event.lease_owner = dispatcher_id
            event.lease_expires_at = lease_until
            event.available_at = lease_until
            event.dispatch_attempts += 1
            event.version += 1
        await session.flush()
        return tuple(
            LeasedOutboxEvent(
                outbox_event_id=event.outbox_event_id,
                event_type=event.event_type,
                reference_type=event.reference_type,
                reference_id=event.reference_id,
                version=event.version,
            )
            for event in events
        )

    # 1. 输入：调用方传入的 self、outbox_event_id、dispatcher_id、expected_version、now、target_status、error_code。
    # 2. 逻辑：校验并执行状态迁移，并遵守 PostgresOutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _transition_active_lease(
        self,
        *,
        outbox_event_id: UUID,
        dispatcher_id: str,
        expected_version: int,
        now: datetime,
        target_status: OutboxStatus,
        error_code: str | None,
    ) -> bool:
        values: dict[str, object] = {
            "status": target_status,
            "lease_owner": None,
            "lease_expires_at": None,
            "version": OutboxEvent.version + 1,
            "dispatch_error_code": error_code,
        }
        if target_status == OutboxStatus.DISPATCHED:
            values["dispatched_at"] = now

        async with self._session_factory() as session, session.begin():
            statement = (
                update(OutboxEvent)
                .where(
                    OutboxEvent.outbox_event_id == outbox_event_id,
                    OutboxEvent.status == OutboxStatus.DISPATCHING,
                    OutboxEvent.lease_owner == dispatcher_id,
                    OutboxEvent.lease_expires_at > now,
                    OutboxEvent.version == expected_version,
                )
                .values(**values)
            )
            result = cast(CursorResult[Any], await session.execute(statement))
            return bool(result.rowcount)

    # 1. 输入：调用方传入的 error_code。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 PostgresOutboxDispatchPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_stable_error_code(error_code: str) -> None:
        if error_code not in STABLE_DISPATCH_ERROR_CODES:
            raise ValueError("Outbox dispatch errors must use a stable error code")
