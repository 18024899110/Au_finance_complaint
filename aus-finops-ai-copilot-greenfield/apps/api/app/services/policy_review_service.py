"""Human policy review with immutable lifecycle evidence."""

from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.evidence import EvidenceSourceVersion
from apps.api.app.models.policy import (
    PolicyVersionLifecycleEvent,
    PolicyVersionLifecycleState,
    TenantPolicy,
    TenantPolicyVersion,
)
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import (
    AuthorizationDenied,
    has_base_permission,
    require_human_actor,
)
from apps.api.app.security.types import AuthorizedActor, HumanRole
from apps.api.app.services.tenant_policy_service import _policy_ref
from packages.schemas.policy_types import (
    PolicyActivationStatus,
    PolicyApprovalStatus,
    PolicyVersionRef,
)


class PolicyReviewConflict(ValueError):
    """The policy version cannot receive the requested review decision."""


class PolicyReviewService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、actor、tenant_id、policy_id、source_version_id、decision、reason、expected_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 PolicyVersionRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decide(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        policy_id: UUID,
        source_version_id: UUID,
        decision: Literal["approve", "reject"],
        reason: str,
        expected_version: int,
    ) -> PolicyVersionRef:
        self._require_reviewer(actor=actor, tenant_id=tenant_id)
        if not reason.strip():
            raise PolicyReviewConflict("policy_review_reason_required")
        async with self._session.begin():
            policy = await self._load_policy(tenant_id=tenant_id, policy_id=policy_id)
            version = await self._load_version(
                tenant_id=tenant_id, policy_id=policy_id, source_version_id=source_version_id
            )
            state = await self._session.get(
                PolicyVersionLifecycleState, version.policy_version_id, with_for_update=True
            )
            source = await self._session.get(EvidenceSourceVersion, source_version_id, with_for_update=True)
            if state is None or source is None or source.tenant_id != tenant_id:
                raise PolicyReviewConflict("policy_version_lifecycle_unavailable")
            if state.version != expected_version:
                raise PolicyReviewConflict("stale_policy_review")
            if policy.created_by == actor.user_id:
                raise AuthorizationDenied("policy_uploader_cannot_review_own_version")
            if (
                state.approval_status != PolicyApprovalStatus.NOT_SUBMITTED.value
                or state.activation_status != PolicyActivationStatus.PENDING_REVIEW.value
                or source.processing_status not in {"ready", "ready_with_warning"}
            ):
                raise PolicyReviewConflict("policy_version_not_ready_for_review")
            approval_status, activation_status, event_type = self._decision_state(decision)
            state.approval_status = approval_status
            state.activation_status = activation_status
            state.version += 1
            self._session.add(
                PolicyVersionLifecycleEvent(
                    policy_version_id=version.policy_version_id,
                    event_number=state.version,
                    event_type=event_type,
                    approval_status=approval_status,
                    activation_status=activation_status,
                    actor_id=actor.user_id,
                    reason_code="human_policy_review",
                )
            )
            await self._session.flush()
            return _policy_ref(policy=policy, version=version, state=state)

    # 1. 输入：调用方传入的 self、tenant_id、policy_id。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PolicyReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantPolicy；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_policy(self, *, tenant_id: UUID, policy_id: UUID) -> TenantPolicy:
        policy = await self._session.scalar(
            select(TenantPolicy)
            .where(TenantPolicy.tenant_id == tenant_id, TenantPolicy.policy_id == policy_id)
            .with_for_update()
        )
        if policy is None:
            raise PolicyReviewConflict("policy_not_found")
        return policy

    # 1. 输入：调用方传入的 self、tenant_id、policy_id、source_version_id。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PolicyReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantPolicyVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_version(
        self, *, tenant_id: UUID, policy_id: UUID, source_version_id: UUID
    ) -> TenantPolicyVersion:
        version = await self._session.scalar(
            select(TenantPolicyVersion)
            .where(
                TenantPolicyVersion.tenant_id == tenant_id,
                TenantPolicyVersion.policy_id == policy_id,
                TenantPolicyVersion.source_version_id == source_version_id,
            )
            .with_for_update()
        )
        if version is None:
            raise PolicyReviewConflict("policy_version_not_found")
        return version

    # 1. 输入：调用方传入的 decision。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[str, str, str]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _decision_state(decision: Literal["approve", "reject"]) -> tuple[str, str, str]:
        if decision == "approve":
            return (
                PolicyApprovalStatus.APPROVED.value,
                PolicyActivationStatus.PENDING_INDEX.value,
                "approved",
            )
        return (
            PolicyApprovalStatus.REJECTED.value,
            PolicyActivationStatus.WITHDRAWN.value,
            "rejected",
        )

    # 1. 输入：调用方传入的 actor、tenant_id。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 PolicyReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_reviewer(*, actor: AuthorizedActor, tenant_id: UUID) -> None:
        require_human_actor(actor)
        if actor.tenant_id != tenant_id or HumanRole.COMPLIANCE_REVIEWER not in actor.roles:
            raise AuthorizationDenied("compliance_reviewer_required")
        if not has_base_permission(actor, Permission.POLICY_APPROVE):
            raise AuthorizationDenied("policy_approval_permission_required")
