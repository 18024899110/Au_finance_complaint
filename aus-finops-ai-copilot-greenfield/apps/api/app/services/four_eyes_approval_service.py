from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.security import (
    ApprovalDecision,
    ApprovalPurpose,
    ApprovalRequest,
    ApprovalRequestStatus,
    Decision,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import (
    AuthorizationDenied,
    has_base_permission,
    require_human_actor,
)
from apps.api.app.security.types import AuthorizedActor, HumanRole
from apps.api.app.services.audit_service import AuditEvent, AuditService


class ApprovalConflict(ValueError):
    """Approval cannot be applied safely and needs a new request."""


class FourEyesApprovalService:
    # 1. 输入：调用方传入的 self、session、repository。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 FourEyesApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession, repository: SecurityRepository) -> None:
        self._session = session
        self._repository = repository
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、purpose、target_type、target_id、target_version、target_hash、expires_at。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 FourEyesApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 ApprovalRequest；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def propose(
        self,
        *,
        actor: AuthorizedActor,
        purpose: ApprovalPurpose,
        target_type: str,
        target_id: UUID,
        target_version: int,
        target_hash: str,
        expires_at: datetime,
    ) -> ApprovalRequest:
        self._require_approval_actor(actor, purpose=purpose, is_decision=False)
        if expires_at <= datetime.now(UTC):
            raise ApprovalConflict("Approval request has already expired")
        request = ApprovalRequest(
            tenant_id=actor.tenant_id,
            purpose=purpose.value,
            target_type=target_type,
            target_id=target_id,
            target_version=target_version,
            target_hash=target_hash,
            proposed_by=actor.user_id,
            expires_at=expires_at,
        )
        self._session.add(request)
        await self._session.flush()
        await self._audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                actor=actor,
                action="approval.proposed",
                object_type="approval_request",
                object_id=str(request.request_id),
                data_classification="operational",
                before_summary=None,
                after_summary={"purpose": request.purpose, "status": request.status},
                metadata={"target_type": target_type, "target_version": target_version},
            )
        )
        return request

    # 1. 输入：调用方传入的 self、actor、request_id、decision、reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 FourEyesApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 ApprovalRequest；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decide(
        self,
        *,
        actor: AuthorizedActor,
        request_id: UUID,
        decision: Decision,
        reason: str,
    ) -> ApprovalRequest:
        request = await self._repository.lock_approval_request(
            request_id=request_id, tenant_id=actor.tenant_id
        )
        if request is None:
            raise ApprovalConflict("Approval request is not available")
        try:
            purpose = ApprovalPurpose(request.purpose)
        except ValueError as error:
            raise ApprovalConflict("Approval request purpose is invalid") from error
        self._require_approval_actor(actor, purpose=purpose, is_decision=True)
        if request.status != ApprovalRequestStatus.PENDING:
            raise ApprovalConflict("Approval request is no longer pending")
        expires_at = request.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= datetime.now(UTC):
            request.status = ApprovalRequestStatus.EXPIRED
            await self._session.flush()
            raise ApprovalConflict("Approval request expired")
        if request.proposed_by == actor.user_id:
            raise AuthorizationDenied("A proposer cannot approve their own request")
        record = ApprovalDecision(
            request_id=request.request_id,
            actor_id=actor.user_id,
            decision=decision.value,
            reason=reason,
            actor_roles=sorted(role.value for role in actor.roles),
        )
        self._session.add(record)
        request.status = (
            ApprovalRequestStatus.APPROVED
            if decision is Decision.APPROVE
            else ApprovalRequestStatus.REJECTED
        )
        try:
            await self._session.flush()
        except IntegrityError as error:
            raise ApprovalConflict("Actor has already decided this request") from error
        await self._audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                actor=actor,
                action="approval.decided",
                object_type="approval_request",
                object_id=str(request.request_id),
                data_classification="operational",
                before_summary=None,
                after_summary={"decision": decision.value, "status": request.status},
                metadata={"purpose": request.purpose},
            )
        )
        return request

    # 1. 输入：调用方传入的 actor、purpose、is_decision。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 FourEyesApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_approval_actor(
        actor: AuthorizedActor, *, purpose: ApprovalPurpose, is_decision: bool
    ) -> None:
        require_human_actor(actor)
        if purpose is ApprovalPurpose.ATTACHMENT_QUARANTINE_RELEASE:
            return
        if purpose is ApprovalPurpose.OFFICIAL_SOURCE_ALLOWLIST:
            required_permission = (
                Permission.OFFICIAL_SOURCE_APPROVE
                if is_decision
                else Permission.OFFICIAL_SOURCE_PROPOSE
            )
            if HumanRole.SYSTEM_ADMINISTRATOR not in actor.roles or not has_base_permission(
                actor, required_permission
            ):
                raise AuthorizationDenied("An authorized system administrator is required")
            return
        if purpose is ApprovalPurpose.OFFICIAL_AUTHORITY_SCOPE:
            required_role = (
                HumanRole.COMPLIANCE_REVIEWER if is_decision else HumanRole.KNOWLEDGE_MANAGER
            )
            required_permission = (
                Permission.OFFICIAL_AUTHORITY_SCOPE_APPROVE
                if is_decision
                else Permission.OFFICIAL_AUTHORITY_SCOPE_PROPOSE
            )
            if required_role not in actor.roles or not has_base_permission(actor, required_permission):
                raise AuthorizationDenied("An authorized scope reviewer is required")
            return
        if purpose is ApprovalPurpose.EXPERIENCE_FEATURE_ENABLE:
            required_permission = (
                Permission.EXPERIENCE_FEATURE_MANAGE
                if is_decision
                else Permission.EXPERIENCE_FEATURE_MANAGE
            )
            if HumanRole.SYSTEM_ADMINISTRATOR not in actor.roles or not has_base_permission(
                actor, required_permission
            ):
                raise AuthorizationDenied("An authorized system administrator is required")
            return
        if HumanRole.SYSTEM_ADMINISTRATOR not in actor.roles or not has_base_permission(
            actor, Permission.TENANT_IDENTITY_MANAGE
        ):
            raise AuthorizationDenied("An authorized system administrator is required")
