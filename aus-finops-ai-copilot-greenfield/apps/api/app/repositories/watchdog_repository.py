"""PostgreSQL persistence operations for bounded Watchdog crash recovery."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Protocol, cast
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.app.domain.runtime.state_machines import (
    TransitionReason,
    require_run_transition,
    require_turn_transition,
)
from apps.api.app.models.conversation import (
    AgentRun,
    AgentRunStatus,
    Conversation,
    ConversationTurn,
    OutboxEvent,
    OutboxStatus,
    TurnStatus,
)
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.schemas.run_events import RunEventInput, RunEventType
from apps.api.app.services.run_event_service import RunEventService
from packages.runtime.checkpoints import CheckpointSummary
from packages.runtime.watchdog import ExpiredRunLease, RecoveryRunSnapshot


class CheckpointSummaryReader(Protocol):
    """Read only checkpoint metadata through the dedicated Checkpointer integration."""

    # 1. 输入：调用方传入的 self、run_id。
    # 2. 逻辑：加载持久化或外部数据，并遵守 CheckpointSummaryReader 所属的业务约束。
    # 3. 输出：返回签名约定的 CheckpointSummary | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def load(self, *, run_id: UUID) -> CheckpointSummary | None: ...


class PostgresWatchdogRepository:
    """Owns recovery leases and atomic same-Run recovery transitions.

    No method loads message records, Evidence, Drafts or checkpoint bodies. The Watchdog receives
    only a metadata projection needed by ``RecoveryPolicy`` and derives all queue references from
    the existing durable Run.
    """

    # 1. 输入：调用方传入的 self、session_factory、checkpoint_reader。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        checkpoint_reader: CheckpointSummaryReader,
    ) -> None:
        self._session_factory = session_factory
        self._checkpoint_reader = checkpoint_reader

    # 1. 输入：调用方传入的 self、watchdog_id、now、recovery_lease_duration、batch_size。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Sequence[ExpiredRunLease]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lease_expired_runs(
        self,
        *,
        watchdog_id: str,
        now: datetime,
        recovery_lease_duration: timedelta,
        batch_size: int,
    ) -> Sequence[ExpiredRunLease]:
        if not watchdog_id.strip():
            raise ValueError("watchdog_id is required")
        if recovery_lease_duration <= timedelta():
            raise ValueError("recovery_lease_duration must be positive")
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")

        async with self._session_factory() as session, session.begin():
            candidates = list(
                (
                    await session.scalars(
                        select(AgentRun)
                        .where(
                            AgentRun.status.in_(
                                (
                                    AgentRunStatus.LEASED,
                                    AgentRunStatus.RUNNING,
                                    AgentRunStatus.CANCELLING,
                                )
                            ),
                            AgentRun.lease_expires_at <= now,
                            or_(
                                AgentRun.recovery_owner.is_(None),
                                AgentRun.recovery_lease_expires_at <= now,
                            ),
                        )
                        .order_by(AgentRun.lease_expires_at, AgentRun.run_id)
                        .limit(batch_size)
                        .with_for_update(skip_locked=True)
                    )
                ).all()
            )
            recovery_lease_expires_at = now + recovery_lease_duration
            for run in candidates:
                run.recovery_owner = watchdog_id
                run.recovery_lease_expires_at = recovery_lease_expires_at
                run.version += 1
            await session.flush()
            return tuple(
                ExpiredRunLease(
                    run_id=run.run_id,
                    version=run.version,
                    run=RecoveryRunSnapshot(
                        run_id=run.run_id,
                        tenant_id=run.tenant_id,
                        case_id=run.case_id,
                        conversation_id=run.conversation_id,
                        turn_id=run.turn_id,
                        attempt_no=run.attempt_no,
                        status=run.status,
                        lease_expires_at=_as_utc(run.lease_expires_at),
                    ),
                )
                for run in candidates
            )

    # 1. 输入：调用方传入的 self、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 CheckpointSummary | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def checkpoint_summary(self, *, run_id: UUID) -> CheckpointSummary | None:
        return await self._checkpoint_reader.load(run_id=run_id)

    # 1. 输入：调用方传入的 self、candidate、watchdog_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def redispatch_same_run(
        self, *, candidate: ExpiredRunLease, watchdog_id: str, now: datetime
    ) -> bool:
        async with self._session_factory() as session, session.begin():
            run = await self._lock_owned_candidate(
                session=session, candidate=candidate, watchdog_id=watchdog_id, now=now
            )
            if run is None:
                return False
            require_run_transition(
                current=AgentRunStatus(run.status),
                target=AgentRunStatus.QUEUED,
                reason=TransitionReason.WORKER_CRASH_RECOVERY,
            )
            run.status = AgentRunStatus.QUEUED
            run.lease_owner = None
            run.lease_expires_at = None
            run.heartbeat_at = None
            run.recovery_owner = None
            run.recovery_lease_expires_at = None
            run.version += 1
            session.add(
                OutboxEvent(
                    tenant_id=run.tenant_id,
                    event_type="agent.run.requested",
                    reference_type="agent_run",
                    reference_id=run.run_id,
                    routing_key="agent_interactive",
                    status=OutboxStatus.PENDING,
                    idempotency_key=(
                        f"agent.run.requested:{run.run_id}:recovery:{candidate.version}"
                    ),
                    available_at=now,
                )
            )
            await RunEventService(RunEventRepository(session)).append(
                run=run,
                event_key=f"run:{run.run_id}:status:{run.version}:run_queued",
                event=RunEventInput(
                    event_type=RunEventType.RUN_QUEUED,
                    payload={"attempt_no": run.attempt_no},
                ),
            )
            await session.flush()
            return True

    # 1. 输入：调用方传入的 self、candidate、watchdog_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def fail_unrecoverable(
        self, *, candidate: ExpiredRunLease, watchdog_id: str, now: datetime
    ) -> bool:
        async with self._session_factory() as session, session.begin():
            run = await self._lock_owned_candidate(
                session=session, candidate=candidate, watchdog_id=watchdog_id, now=now
            )
            if run is None:
                return False
            turn = await session.scalar(
                select(ConversationTurn)
                .where(ConversationTurn.turn_id == run.turn_id)
                .with_for_update()
            )
            conversation = await session.scalar(
                select(Conversation)
                .where(Conversation.conversation_id == run.conversation_id)
                .with_for_update()
            )
            if turn is None or conversation is None or conversation.active_turn_id != run.turn_id:
                return False
            require_run_transition(
                current=AgentRunStatus(run.status),
                target=AgentRunStatus.FAILED,
                reason=TransitionReason.UNRECOVERABLE_FAILURE,
            )
            require_turn_transition(
                current=TurnStatus(turn.status), target=TurnStatus.FAILED
            )
            run.status = AgentRunStatus.FAILED
            run.error_code = "unrecoverable_checkpoint"
            run.completed_at = now
            run.lease_owner = None
            run.lease_expires_at = None
            run.heartbeat_at = None
            run.recovery_owner = None
            run.recovery_lease_expires_at = None
            run.version += 1
            turn.status = TurnStatus.FAILED
            turn.completed_at = now
            turn.terminal_run_id = run.run_id
            turn.version += 1
            conversation.active_turn_id = None
            conversation.version += 1
            await RunEventService(RunEventRepository(session)).append(
                run=run,
                event_key=f"run:{run.run_id}:status:{run.version}:run_failed",
                event=RunEventInput(
                    event_type=RunEventType.RUN_FAILED,
                    payload={"code": "unrecoverable_checkpoint"},
                ),
            )
            await session.flush()
            return True

    # 1. 输入：调用方传入的 self、candidate、watchdog_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def cancel_after_crash(
        self, *, candidate: ExpiredRunLease, watchdog_id: str, now: datetime
    ) -> bool:
        async with self._session_factory() as session, session.begin():
            run = await self._lock_owned_candidate(
                session=session, candidate=candidate, watchdog_id=watchdog_id, now=now
            )
            if run is None:
                return False
            turn = await session.scalar(
                select(ConversationTurn)
                .where(ConversationTurn.turn_id == run.turn_id)
                .with_for_update()
            )
            conversation = await session.scalar(
                select(Conversation)
                .where(Conversation.conversation_id == run.conversation_id)
                .with_for_update()
            )
            if turn is None or conversation is None or conversation.active_turn_id != run.turn_id:
                return False
            require_run_transition(
                current=AgentRunStatus(run.status),
                target=AgentRunStatus.CANCELLED,
                reason=TransitionReason.COOPERATIVE_CANCELLATION,
            )
            require_turn_transition(
                current=TurnStatus(turn.status), target=TurnStatus.CANCELLED
            )
            run.status = AgentRunStatus.CANCELLED
            run.completed_at = now
            run.lease_owner = None
            run.lease_expires_at = None
            run.heartbeat_at = None
            run.recovery_owner = None
            run.recovery_lease_expires_at = None
            run.version += 1
            turn.status = TurnStatus.CANCELLED
            turn.completed_at = now
            turn.terminal_run_id = run.run_id
            turn.version += 1
            conversation.active_turn_id = None
            conversation.version += 1
            await RunEventService(RunEventRepository(session)).append(
                run=run,
                event_key=f"run:{run.run_id}:status:{run.version}:run_cancelled",
                event=RunEventInput(event_type=RunEventType.RUN_CANCELLED, payload={"code": None}),
            )
            await session.flush()
            return True

    # 1. 输入：调用方传入的 session、candidate、watchdog_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PostgresWatchdogRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentRun | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    async def _lock_owned_candidate(
        *,
        session: AsyncSession,
        candidate: ExpiredRunLease,
        watchdog_id: str,
        now: datetime,
    ) -> AgentRun | None:
        return cast(
            AgentRun | None,
            await session.scalar(
                select(AgentRun)
                .where(
                    and_(
                        AgentRun.run_id == candidate.run_id,
                        AgentRun.version == candidate.version,
                        AgentRun.recovery_owner == watchdog_id,
                        AgentRun.recovery_lease_expires_at > now,
                    )
                )
                .with_for_update()
            ),
        )


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 datetime | None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
