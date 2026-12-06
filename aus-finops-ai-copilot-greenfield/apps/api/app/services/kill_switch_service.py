from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.security import (
    ApprovalPurpose,
    ApprovalRequest,
    ApprovalRequestStatus,
    KillSwitchEvent,
    KillSwitchScope,
    KillSwitchState,
    KillSwitchStatus,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied, has_base_permission
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.four_eyes_approval_service import FourEyesApprovalService


class KillSwitchService:
    # 1. 输入：调用方传入的 self、session、repository。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 KillSwitchService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession, repository: SecurityRepository) -> None:
        self._session = session
        self._approvals = FourEyesApprovalService(session, repository)
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、scope、feature_key、reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 KillSwitchService 所属的业务约束。
    # 3. 输出：返回签名约定的 KillSwitchState；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def engage(
        self,
        *,
        actor: AuthorizedActor,
        scope: KillSwitchScope,
        feature_key: str | None,
        reason: str,
    ) -> KillSwitchState:
        self._require_permission(actor, scope, restore=False)
        state = await self._lock_state(actor.tenant_id, scope, feature_key)
        old = KillSwitchStatus(state.state) if state else KillSwitchStatus.DISENGAGED
        if state is None:
            state = KillSwitchState(
                tenant_id=None if scope is KillSwitchScope.GLOBAL else actor.tenant_id,
                scope=scope.value,
                feature_key=feature_key,
            )
            self._session.add(state)
            await self._session.flush()
        state.state = KillSwitchStatus.ENGAGED
        state.engaged_reason = reason
        state.engaged_by = actor.user_id
        state.restore_request_id = None
        state.version += 1
        self._session.add(
            KillSwitchEvent(
                kill_switch_id=state.kill_switch_id,
                from_state=old.value,
                to_state=KillSwitchStatus.ENGAGED.value,
                reason=reason,
                actor_id=actor.user_id,
            )
        )
        await self._session.flush()
        await self._record_audit(actor, state, "kill_switch.engaged")
        return state

    # 1. 输入：调用方传入的 self、actor、scope、feature_key、reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 KillSwitchService 所属的业务约束。
    # 3. 输出：返回签名约定的 KillSwitchState；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def request_restore(
        self,
        *,
        actor: AuthorizedActor,
        scope: KillSwitchScope,
        feature_key: str | None,
        reason: str,
    ) -> KillSwitchState:
        self._require_permission(actor, scope, restore=True)
        state = await self._lock_state(actor.tenant_id, scope, feature_key)
        if state is None or KillSwitchStatus(state.state) != KillSwitchStatus.ENGAGED:
            raise ValueError("Only an engaged Kill Switch can be restored")
        request = await self._approvals.propose(
            actor=actor,
            purpose=ApprovalPurpose.KILL_SWITCH_RESTORE,
            target_type="kill_switch",
            target_id=state.kill_switch_id,
            target_version=state.version,
            target_hash=f"kill-switch:{state.kill_switch_id}:{state.version}",
            expires_at=datetime.now(UTC) + timedelta(hours=24),
        )
        state.state = KillSwitchStatus.RESTORE_PENDING
        state.restore_request_id = request.request_id
        state.version += 1
        self._session.add(
            KillSwitchEvent(
                kill_switch_id=state.kill_switch_id,
                from_state=KillSwitchStatus.ENGAGED.value,
                to_state=KillSwitchStatus.RESTORE_PENDING.value,
                reason=reason,
                actor_id=actor.user_id,
                approval_request_id=request.request_id,
            )
        )
        await self._session.flush()
        await self._record_audit(actor, state, "kill_switch.restore_requested")
        return state

    # 1. 输入：调用方传入的 self、actor、scope、feature_key、reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 KillSwitchService 所属的业务约束。
    # 3. 输出：返回签名约定的 KillSwitchState；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def restore(
        self,
        *,
        actor: AuthorizedActor,
        scope: KillSwitchScope,
        feature_key: str | None,
        reason: str,
    ) -> KillSwitchState:
        self._require_permission(actor, scope, restore=True)
        state = await self._lock_state(actor.tenant_id, scope, feature_key)
        if state is None or KillSwitchStatus(state.state) != KillSwitchStatus.RESTORE_PENDING:
            raise ValueError("No approved restoration is pending")
        request = await self._session.get(ApprovalRequest, state.restore_request_id)
        if request is None or request.status is not ApprovalRequestStatus.APPROVED:
            raise AuthorizationDenied("A distinct administrator approval is required")
        if request.proposed_by == actor.user_id:
            raise AuthorizationDenied("The restoration proposer cannot execute restoration")
        old = state.state
        state.state = KillSwitchStatus.DISENGAGED
        state.restore_request_id = None
        state.version += 1
        self._session.add(
            KillSwitchEvent(
                kill_switch_id=state.kill_switch_id,
                from_state=old.value,
                to_state=KillSwitchStatus.DISENGAGED.value,
                reason=reason,
                actor_id=actor.user_id,
                approval_request_id=request.request_id,
            )
        )
        await self._session.flush()
        await self._record_audit(actor, state, "kill_switch.restored")
        return state

    # 1. 输入：调用方传入的 self、tenant_id、feature_key。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 KillSwitchService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def require_enabled(self, *, tenant_id: UUID, feature_key: str) -> None:
        for scope, key in (
            (KillSwitchScope.GLOBAL, None),
            (KillSwitchScope.TENANT, None),
            (KillSwitchScope.FEATURE, feature_key),
        ):
            state = await self._session.scalar(
                select(KillSwitchState).where(
                    KillSwitchState.tenant_id
                    == (None if scope is KillSwitchScope.GLOBAL else tenant_id),
                    KillSwitchState.scope == scope.value,
                    KillSwitchState.feature_key == key,
                    KillSwitchState.state.in_(
                        [KillSwitchStatus.ENGAGED, KillSwitchStatus.RESTORE_PENDING]
                    ),
                )
            )
            if state is not None:
                raise AuthorizationDenied("Operation is disabled by Kill Switch")

    # 1. 输入：调用方传入的 self、tenant_id、scope、feature_key。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 KillSwitchService 所属的业务约束。
    # 3. 输出：返回签名约定的 KillSwitchState | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lock_state(
        self, tenant_id: UUID, scope: KillSwitchScope, feature_key: str | None
    ) -> KillSwitchState | None:
        value = await self._session.scalar(
            select(KillSwitchState)
            .where(
                KillSwitchState.tenant_id
                == (None if scope is KillSwitchScope.GLOBAL else tenant_id),
                KillSwitchState.scope == scope.value,
                KillSwitchState.feature_key == feature_key,
            )
            .with_for_update()
        )
        if value is None:
            return None
        assert isinstance(value, KillSwitchState)
        return value

    # 1. 输入：调用方传入的 actor、scope、restore。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 KillSwitchService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_permission(
        actor: AuthorizedActor, scope: KillSwitchScope, *, restore: bool
    ) -> None:
        permission = (
            Permission.PLATFORM_KILL_SWITCH_RESTORE
            if scope is KillSwitchScope.GLOBAL and restore
            else Permission.PLATFORM_KILL_SWITCH_ENGAGE
            if scope is KillSwitchScope.GLOBAL
            else Permission.TENANT_KILL_SWITCH_RESTORE
            if restore
            else Permission.TENANT_KILL_SWITCH_ENGAGE
        )
        if not has_base_permission(actor, permission):
            raise AuthorizationDenied("Kill Switch permission is required")

    # 1. 输入：调用方传入的 self、actor、state、action。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 KillSwitchService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _record_audit(
        self, actor: AuthorizedActor, state: KillSwitchState, action: str
    ) -> None:
        await self._audit.record(
            AuditEvent(
                tenant_id=state.tenant_id,
                actor=actor,
                action=action,
                object_type="kill_switch",
                object_id=str(state.kill_switch_id),
                data_classification="operational",
                before_summary=None,
                after_summary={"scope": state.scope, "state": state.state, "version": state.version},
                metadata={"feature_key": state.feature_key or ""},
            )
        )
