"""Atomic policy activation after source-level Milvus reconciliation."""

from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.policy import (
    PolicyVersionLifecycleEvent,
    PolicyVersionLifecycleState,
    TenantPolicy,
    TenantPolicyVersion,
)
from apps.api.app.models.search_index import SourceIndexManifest
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.draft_invalidation_service import DraftInvalidationService
from apps.api.app.services.tenant_policy_service import _policy_ref
from packages.schemas.policy_types import PolicyActivationStatus, PolicyVersionRef


class PolicyActivationConflict(ValueError):
    """The requested policy version cannot become active from current truth."""


class PolicyActivationService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、policy_id、source_version_id、reconciliation_id、expected_policy_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 PolicyVersionRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def activate_verified_version(
        self,
        *,
        tenant_id: UUID,
        policy_id: UUID,
        source_version_id: UUID,
        reconciliation_id: UUID,
        expected_policy_version: int,
    ) -> PolicyVersionRef:
        async with self._session.begin():
            policy = await self._policy(tenant_id=tenant_id, policy_id=policy_id)
            if policy.version != expected_policy_version:
                raise PolicyActivationConflict("stale_policy_activation")
            version = await self._version(
                tenant_id=tenant_id, policy_id=policy_id, source_version_id=source_version_id
            )
            state = await self._state(version.policy_version_id)
            manifest = await self._session.get(SourceIndexManifest, reconciliation_id, with_for_update=True)
            if not self._manifest_proves_source(manifest, tenant_id, version):
                raise PolicyActivationConflict("policy_source_reconciliation_incomplete")
            if (
                policy.pending_policy_version_id != version.policy_version_id
                or state.approval_status != "approved"
                or state.activation_status != PolicyActivationStatus.PENDING_INDEX.value
            ):
                raise PolicyActivationConflict("policy_version_not_pending_activation")
            await self._supersede_current(
                policy=policy,
                reconciliation_id=reconciliation_id,
            )
            policy.current_policy_version_id = version.policy_version_id
            policy.pending_policy_version_id = None
            policy.version += 1
            state.activation_status = PolicyActivationStatus.ACTIVE.value
            state.version += 1
            self._event(state, "activated", "source_reconciliation_complete")
            await self._session.flush()
            return _policy_ref(policy=policy, version=version, state=state)

    # 1. 输入：调用方传入的 self、tenant_id、policy_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantPolicy；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _policy(self, *, tenant_id: UUID, policy_id: UUID) -> TenantPolicy:
        policy = await self._session.scalar(
            select(TenantPolicy)
            .where(TenantPolicy.tenant_id == tenant_id, TenantPolicy.policy_id == policy_id)
            .with_for_update()
        )
        if policy is None:
            raise PolicyActivationConflict("policy_not_found")
        return policy

    # 1. 输入：调用方传入的 self、tenant_id、policy_id、source_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantPolicyVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _version(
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
            raise PolicyActivationConflict("policy_version_not_found")
        return version

    # 1. 输入：调用方传入的 self、policy_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 PolicyVersionLifecycleState；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _state(self, policy_version_id: UUID) -> PolicyVersionLifecycleState:
        state = await self._session.get(PolicyVersionLifecycleState, policy_version_id, with_for_update=True)
        if state is None:
            raise PolicyActivationConflict("policy_lifecycle_state_not_found")
        return state

    # 1. 输入：调用方传入的 self、policy、reconciliation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _supersede_current(self, *, policy: TenantPolicy, reconciliation_id: UUID) -> None:
        if policy.current_policy_version_id is None:
            return
        current_version = await self._current_version(
            tenant_id=policy.tenant_id,
            policy_version_id=policy.current_policy_version_id,
        )
        current = await self._state(policy.current_policy_version_id)
        current.activation_status = PolicyActivationStatus.SUPERSEDED.value
        current.version += 1
        self._event(current, "superseded", "new_policy_version_activated")
        await DraftInvalidationService(self._session).invalidate_for_dependency_change(
            actor=_policy_activation_actor(policy.tenant_id),
            dependency_type="policy_version",
            dependency_id=current_version.policy_version_id,
            dependency_version=current_version.version_number,
            reason_code="new_policy_version_activated",
            operation_id=reconciliation_id,
        )

    # 1. 输入：调用方传入的 self、tenant_id、policy_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantPolicyVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _current_version(
        self, *, tenant_id: UUID, policy_version_id: UUID
    ) -> TenantPolicyVersion:
        version = await self._session.scalar(
            select(TenantPolicyVersion)
            .where(
                TenantPolicyVersion.tenant_id == tenant_id,
                TenantPolicyVersion.policy_version_id == policy_version_id,
            )
            .with_for_update()
        )
        if version is None:
            raise PolicyActivationConflict("current_policy_version_not_found")
        return version

    # 1. 输入：调用方传入的 manifest、tenant_id、version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _manifest_proves_source(
        manifest: SourceIndexManifest | None, tenant_id: UUID, version: TenantPolicyVersion
    ) -> bool:
        return bool(
            manifest
            and manifest.tenant_id == tenant_id
            and manifest.source_id == version.source_id
            and manifest.source_version_id == version.source_version_id
            and manifest.reconciliation_status == "complete"
            and manifest.proof_at is not None
            and manifest.expected_child_count > 0
            and manifest.searchable_verified_count == manifest.expected_child_count
        )

    # 1. 输入：调用方传入的 self、state、event_type、reason_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyActivationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _event(self, state: PolicyVersionLifecycleState, event_type: str, reason_code: str) -> None:
        self._session.add(
            PolicyVersionLifecycleEvent(
                policy_version_id=state.policy_version_id,
                event_number=state.version,
                event_type=event_type,
                approval_status=state.approval_status,
                activation_status=state.activation_status,
                actor_id=None,
                reason_code=reason_code,
            )
        )


# 1. 输入：调用方传入的 tenant_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AuthorizedActor；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _policy_activation_actor(tenant_id: UUID) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid5(NAMESPACE_URL, f"system:policy-activation:{tenant_id}"),
        actor_type=ActorType.SYSTEM,
        user_id=None,
        tenant_id=tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="policy-activation",
    )
