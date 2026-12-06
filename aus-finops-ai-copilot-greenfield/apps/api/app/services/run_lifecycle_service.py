"""Deterministic Run lease, lifecycle and cancellation transactions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
    TurnStatus,
)
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.schemas.run_events import RunEventInput, RunEventType
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.run_event_service import RunEventService


class RunLeaseRejected(RuntimeError):
    """A duplicate delivery cannot execute the Run at this point."""


class LeaseLostError(RuntimeError):
    """Worker must stop at the current safe boundary after losing its lease."""


class CancellationRequested(RuntimeError):
    """The graph adapter translates this into terminal cancellation at a safe boundary."""


class RunClaimRejectionCode(StrEnum):
    TERMINAL = "terminal"
    LEASE_HELD = "lease_held"
    NOT_DISPATCHABLE = "not_dispatchable"


@dataclass(frozen=True, slots=True)
class ClaimedRun:
    run_id: UUID
    tenant_id: UUID
    case_id: UUID
    conversation_id: UUID
    turn_id: UUID
    attempt_no: int
    version: int
    lease_owner: str
    lease_expires_at: datetime
    checkpoint_thread_id: str


@dataclass(frozen=True, slots=True)
class ClaimRejected:
    run_id: UUID
    code: RunClaimRejectionCode


@dataclass(frozen=True, slots=True)
class RunControlResponse:
    run_id: UUID
    turn_id: UUID
    run_status: AgentRunStatus
    turn_status: TurnStatus
    version: int


class RunLeaseService:
    """Claims exactly one queued Run using an owner/version-bound lease."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLeaseService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、run_id、worker_id、now、lease_duration。
    # 2. 逻辑：原子申领待处理工作，并遵守 RunLeaseService 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedRun | ClaimRejected；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def claim(
        self, *, run_id: UUID, worker_id: str, now: datetime, lease_duration: timedelta
    ) -> ClaimedRun | ClaimRejected:
        if not worker_id.strip() or lease_duration <= timedelta():
            raise ValueError("worker_id and a positive lease duration are required")
        async with self._session.begin():
            run = await self._lock_run(run_id=run_id)
            if run is None or run.status not in {AgentRunStatus.QUEUED, AgentRunStatus.LEASED}:
                return ClaimRejected(run_id, RunClaimRejectionCode.TERMINAL)
            if run.status == AgentRunStatus.LEASED:
                return ClaimRejected(run_id, RunClaimRejectionCode.LEASE_HELD)
            require_run_transition(current=AgentRunStatus(run.status), target=AgentRunStatus.LEASED)
            run.status = AgentRunStatus.LEASED
            run.lease_owner = worker_id
            run.lease_expires_at = now + lease_duration
            run.heartbeat_at = now
            run.version += 1
            await self._session.flush()
            return _claimed(run)

    # 1. 输入：调用方传入的 self、claimed_run、now、lease_duration。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLeaseService 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedRun；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def heartbeat(
        self, *, claimed_run: ClaimedRun, now: datetime, lease_duration: timedelta
    ) -> ClaimedRun:
        if lease_duration <= timedelta():
            raise ValueError("a positive lease duration is required")
        async with self._session.begin():
            run = await self._lock_run(run_id=claimed_run.run_id)
            if (
                run is None
                or run.version != claimed_run.version
                or run.lease_owner != claimed_run.lease_owner
                or run.lease_expires_at is None
                or run.lease_expires_at <= now
                or run.status not in {AgentRunStatus.LEASED, AgentRunStatus.RUNNING}
            ):
                raise LeaseLostError("Run lease is no longer owned by this worker")
            run.heartbeat_at = now
            run.lease_expires_at = now + lease_duration
            run.version += 1
            await self._session.flush()
            return _claimed(run)

    # 1. 输入：调用方传入的 self、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLeaseService 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentRun | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lock_run(self, *, run_id: UUID) -> AgentRun | None:
        return cast(
            AgentRun | None,
            await self._session.scalar(
                select(AgentRun).where(AgentRun.run_id == run_id).with_for_update()
            ),
        )


class RunLifecycleService:
    """Owns state transitions that affect the active Conversation Turn lock."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._events = RunEventService(RunEventRepository(session))

    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedRun；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def mark_running(self, *, claimed_run: ClaimedRun) -> ClaimedRun:
        async with self._session.begin():
            run = await self._locked_owned_run(claimed_run)
            turn = await self._locked_turn(run=run)
            require_run_transition(
                current=AgentRunStatus(run.status), target=AgentRunStatus.RUNNING
            )
            resuming = turn.status == TurnStatus.RUNNING and run.started_at is not None
            if not resuming:
                require_turn_transition(current=TurnStatus(turn.status), target=TurnStatus.RUNNING)
            run.status = AgentRunStatus.RUNNING
            run.started_at = run.started_at or datetime.now().astimezone()
            run.version += 1
            if not resuming:
                turn.status = TurnStatus.RUNNING
                turn.started_at = turn.started_at or run.started_at
                turn.version += 1
            await self._append_status_event(run, RunEventType.RUN_STARTED, {"code": None})
            await self._session.flush()
            return _claimed(run)

    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 RunControlResponse；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def complete(self, *, claimed_run: ClaimedRun) -> RunControlResponse:
        return await self._finalize(
            claimed_run=claimed_run,
            run_status=AgentRunStatus.COMPLETED,
            turn_status=TurnStatus.COMPLETED,
            event_type=RunEventType.RUN_COMPLETED,
            code=None,
            reason=TransitionReason.NORMAL_COMPLETION,
        )

    # 1. 输入：调用方传入的 self、claimed_run、error_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 RunControlResponse；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def fail(self, *, claimed_run: ClaimedRun, error_code: str) -> RunControlResponse:
        return await self._finalize(
            claimed_run=claimed_run,
            run_status=AgentRunStatus.FAILED,
            turn_status=TurnStatus.FAILED,
            event_type=RunEventType.RUN_FAILED,
            code=error_code,
            reason=TransitionReason.UNRECOVERABLE_FAILURE,
        )

    # 1. 输入：调用方传入的 self、claimed_run、exhausted_dimension。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 RunControlResponse；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def mark_resource_limit(
        self, *, claimed_run: ClaimedRun, exhausted_dimension: str
    ) -> RunControlResponse:
        return await self._finalize(
            claimed_run=claimed_run,
            run_status=AgentRunStatus.RESOURCE_LIMIT_REACHED,
            turn_status=TurnStatus.RESOURCE_LIMIT_REACHED,
            event_type=RunEventType.RESOURCE_LIMIT_REACHED,
            code=exhausted_dimension,
            reason=TransitionReason.RESOURCE_LIMIT,
        )

    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 RunControlResponse；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def cancel_at_safe_boundary(self, *, claimed_run: ClaimedRun) -> RunControlResponse:
        return await self._finalize(
            claimed_run=claimed_run,
            run_status=AgentRunStatus.CANCELLED,
            turn_status=TurnStatus.CANCELLED,
            event_type=RunEventType.RUN_CANCELLED,
            code=None,
            reason=TransitionReason.COOPERATIVE_CANCELLATION,
            allow_cancellation_version_change=True,
        )

    # 1. 输入：调用方传入的 self、claimed_run、run_status、turn_status、event_type、code、reason、allow_cancellation_version_change。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 RunControlResponse；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _finalize(
        self,
        *,
        claimed_run: ClaimedRun,
        run_status: AgentRunStatus,
        turn_status: TurnStatus,
        event_type: RunEventType,
        code: str | None,
        reason: TransitionReason,
        allow_cancellation_version_change: bool = False,
    ) -> RunControlResponse:
        async with self._session.begin():
            run = await self._locked_owned_run(
                claimed_run, allow_cancellation_version_change=allow_cancellation_version_change
            )
            require_run_transition(
                current=AgentRunStatus(run.status), target=run_status, reason=reason
            )
            turn = await self._locked_turn(run=run)
            require_turn_transition(current=TurnStatus(turn.status), target=turn_status)
            conversation = await self._locked_conversation(run=run)
            if conversation.active_turn_id != turn.turn_id:
                raise LeaseLostError("Conversation active Turn no longer belongs to this Run")
            now = datetime.now().astimezone()
            run.status = run_status
            run.error_code = code
            run.completed_at = now
            run.lease_owner = None
            run.lease_expires_at = None
            run.version += 1
            turn.status = turn_status
            turn.completed_at = now
            turn.terminal_run_id = run.run_id
            turn.version += 1
            conversation.active_turn_id = None
            conversation.version += 1
            await self._append_status_event(run, event_type, {"code": code})
            await self._session.flush()
            return RunControlResponse(run.run_id, turn.turn_id, run_status, turn_status, run.version)

    # 1. 输入：调用方传入的 self、claimed_run、allow_cancellation_version_change。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentRun；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _locked_owned_run(
        self, claimed_run: ClaimedRun, *, allow_cancellation_version_change: bool = False
    ) -> AgentRun:
        run = await self._session.scalar(
            select(AgentRun).where(AgentRun.run_id == claimed_run.run_id).with_for_update()
        )
        if (
            run is None
            or (
                run.version != claimed_run.version
                and not (
                    allow_cancellation_version_change
                    and run.status == AgentRunStatus.CANCELLING
                )
            )
            or run.lease_owner != claimed_run.lease_owner
        ):
            raise LeaseLostError("Run lease is not owned by this worker")
        return run

    # 1. 输入：调用方传入的 self、run。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 ConversationTurn；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _locked_turn(self, *, run: AgentRun) -> ConversationTurn:
        turn = await self._session.scalar(
            select(ConversationTurn).where(ConversationTurn.turn_id == run.turn_id).with_for_update()
        )
        if turn is None:
            raise RuntimeError("Run Turn is missing")
        return turn

    # 1. 输入：调用方传入的 self、run。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 Conversation；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _locked_conversation(self, *, run: AgentRun) -> Conversation:
        conversation = await self._session.scalar(
            select(Conversation)
            .where(Conversation.conversation_id == run.conversation_id)
            .with_for_update()
        )
        if conversation is None:
            raise RuntimeError("Run Conversation is missing")
        return conversation

    # 1. 输入：调用方传入的 self、run、event_type、payload。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _append_status_event(
        self, run: AgentRun, event_type: RunEventType, payload: dict[str, object]
    ) -> None:
        event = RunEventInput(event_type=event_type, payload=payload)
        await self._events.append(
            run=run,
            event_key=f"run:{run.run_id}:status:{run.version}:{event_type.value}",
            event=event,
        )


class RunControlService:
    """Requests cooperative cancellation without revoking Celery work."""

    # 1. 输入：调用方传入的 self、session、authorization。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunControlService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession, authorization: AuthorizationService) -> None:
        self._session = session
        self._authorization = authorization
        self._events = RunEventService(RunEventRepository(session))

    # 1. 输入：调用方传入的 self、actor、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunControlService 所属的业务约束。
    # 3. 输出：返回签名约定的 RunControlResponse；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def request_cancel(self, *, actor: AuthorizedActor, run_id: UUID) -> RunControlResponse:
        async with self._session.begin():
            run = await self._session.scalar(
                select(AgentRun)
                .where(AgentRun.tenant_id == actor.tenant_id, AgentRun.run_id == run_id)
                .with_for_update()
            )
            if run is None:
                raise LookupError("Run is not available in this tenant")
            await self._authorization.require(
                actor, Permission.CASE_RUN, ResourceRef(ResourceType.CASE, run.case_id)
            )
            turn = await self._session.scalar(
                select(ConversationTurn).where(ConversationTurn.turn_id == run.turn_id).with_for_update()
            )
            if turn is None:
                raise RuntimeError("Run Turn is missing")
            if run.status in {AgentRunStatus.CANCELLED, AgentRunStatus.COMPLETED, AgentRunStatus.FAILED}:
                return RunControlResponse(
                    run.run_id,
                    turn.turn_id,
                    AgentRunStatus(run.status),
                    TurnStatus(turn.status),
                    run.version,
                )
            if run.status in {AgentRunStatus.QUEUED, AgentRunStatus.AWAITING_HUMAN}:
                return await self._cancel_without_worker(run=run, turn=turn)
            if run.status in {AgentRunStatus.LEASED, AgentRunStatus.RUNNING}:
                require_run_transition(
                    current=AgentRunStatus(run.status), target=AgentRunStatus.CANCELLING
                )
                require_turn_transition(
                    current=TurnStatus(turn.status), target=TurnStatus.CANCELLING
                )
                now = datetime.now().astimezone()
                run.status = AgentRunStatus.CANCELLING
                run.cancel_requested_at = now
                run.version += 1
                turn.status = TurnStatus.CANCELLING
                turn.cancel_requested_at = now
                turn.version += 1
                await self._events.append(
                    run=run,
                    event_key=f"run:{run.run_id}:status:{run.version}:run_cancelling",
                    event=RunEventInput(event_type=RunEventType.RUN_CANCELLING, payload={"code": None}),
                )
                await self._session.flush()
                return RunControlResponse(
                    run.run_id,
                    turn.turn_id,
                    AgentRunStatus(run.status),
                    TurnStatus(turn.status),
                    run.version,
                )
            return RunControlResponse(
                run.run_id,
                turn.turn_id,
                AgentRunStatus(run.status),
                TurnStatus(turn.status),
                run.version,
            )

    # 1. 输入：调用方传入的 self、claimed_run。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunControlService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def raise_if_requested(self, *, claimed_run: ClaimedRun) -> None:
        # The Worker uses a dedicated session for this probe.  Keep its read transaction bounded so
        # a subsequent terminal transition can establish its own atomic transaction.
        async with self._session.begin():
            run = await self._session.scalar(
                select(AgentRun).where(AgentRun.run_id == claimed_run.run_id)
            )
            if run is None or run.lease_owner != claimed_run.lease_owner:
                raise LeaseLostError("Run lease is no longer owned by this worker")
            if run.status == AgentRunStatus.CANCELLING:
                raise CancellationRequested("Run cancellation was requested")

    # 1. 输入：调用方传入的 self、run、turn。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunControlService 所属的业务约束。
    # 3. 输出：返回签名约定的 RunControlResponse；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _cancel_without_worker(
        self, *, run: AgentRun, turn: ConversationTurn
    ) -> RunControlResponse:
        conversation = await self._session.scalar(
            select(Conversation)
            .where(Conversation.conversation_id == run.conversation_id)
            .with_for_update()
        )
        if conversation is None or conversation.active_turn_id != turn.turn_id:
            raise LeaseLostError("Conversation active Turn no longer belongs to this Run")
        require_run_transition(current=AgentRunStatus(run.status), target=AgentRunStatus.CANCELLING)
        require_run_transition(
            current=AgentRunStatus.CANCELLING,
            target=AgentRunStatus.CANCELLED,
            reason=TransitionReason.COOPERATIVE_CANCELLATION,
        )
        require_turn_transition(current=TurnStatus(turn.status), target=TurnStatus.CANCELLING)
        require_turn_transition(current=TurnStatus.CANCELLING, target=TurnStatus.CANCELLED)
        now = datetime.now().astimezone()
        run.status = AgentRunStatus.CANCELLED
        run.completed_at = now
        run.lease_owner = None
        run.lease_expires_at = None
        run.version += 1
        turn.status = TurnStatus.CANCELLED
        turn.completed_at = now
        turn.terminal_run_id = run.run_id
        turn.version += 1
        conversation.active_turn_id = None
        conversation.version += 1
        await self._events.append(
            run=run,
            event_key=f"run:{run.run_id}:status:{run.version}:run_cancelled",
            event=RunEventInput(event_type=RunEventType.RUN_CANCELLED, payload={"code": None}),
        )
        await self._session.flush()
        return RunControlResponse(
            run.run_id,
            turn.turn_id,
            AgentRunStatus(run.status),
            TurnStatus(turn.status),
            run.version,
        )


# 1. 输入：调用方传入的 run。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ClaimedRun；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _claimed(run: AgentRun) -> ClaimedRun:
    if run.lease_owner is None or run.lease_expires_at is None:
        raise RunLeaseRejected("Claimed Run has no lease")
    return ClaimedRun(
        run_id=run.run_id,
        tenant_id=run.tenant_id,
        case_id=run.case_id,
        conversation_id=run.conversation_id,
        turn_id=run.turn_id,
        attempt_no=run.attempt_no,
        version=run.version,
        lease_owner=run.lease_owner,
        lease_expires_at=run.lease_expires_at,
        checkpoint_thread_id=run.checkpoint_thread_id,
    )
