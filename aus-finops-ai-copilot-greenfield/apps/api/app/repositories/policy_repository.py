"""Tenant-scoped PostgreSQL policy queries and CAS activation primitives."""

from datetime import date
from uuid import UUID

from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.policy import (
    PolicyVersionLifecycleState,
    TenantPolicy,
    TenantPolicyVersion,
)


class PolicyRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、policy_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 PolicyRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantPolicy | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_current_for_update(
        self, *, tenant_id: UUID, policy_id: UUID
    ) -> TenantPolicy | None:
        policy: TenantPolicy | None = await self._session.scalar(
            select(TenantPolicy)
            .where(TenantPolicy.tenant_id == tenant_id, TenantPolicy.policy_id == policy_id)
            .with_for_update()
        )
        return policy

    # 1. 输入：调用方传入的 self、tenant_id、product_area、jurisdiction、applicability_date。
    # 2. 逻辑：按范围列出目标记录，并遵守 PolicyRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[TenantPolicyVersion, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_applicable_current_versions(
        self,
        *,
        tenant_id: UUID,
        product_area: str,
        jurisdiction: str,
        applicability_date: date,
    ) -> tuple[TenantPolicyVersion, ...]:
        rows = await self._session.scalars(
            select(TenantPolicyVersion)
            .join(
                TenantPolicy,
                and_(
                    TenantPolicy.tenant_id == TenantPolicyVersion.tenant_id,
                    TenantPolicy.policy_id == TenantPolicyVersion.policy_id,
                    TenantPolicy.current_policy_version_id == TenantPolicyVersion.policy_version_id,
                ),
            )
            .join(
                PolicyVersionLifecycleState,
                PolicyVersionLifecycleState.policy_version_id
                == TenantPolicyVersion.policy_version_id,
            )
            .where(
                TenantPolicyVersion.tenant_id == tenant_id,
                TenantPolicy.product_area == product_area,
                TenantPolicy.jurisdiction == jurisdiction,
                PolicyVersionLifecycleState.approval_status == "approved",
                PolicyVersionLifecycleState.activation_status == "active",
                TenantPolicyVersion.effective_from <= applicability_date,
                (TenantPolicyVersion.effective_to.is_(None))
                | (TenantPolicyVersion.effective_to >= applicability_date),
            )
            .order_by(TenantPolicyVersion.effective_from.desc(), TenantPolicyVersion.policy_version_id)
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、tenant_id、policy_id、policy_version_id、expected_policy_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantPolicy | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def activate_version(
        self,
        *,
        tenant_id: UUID,
        policy_id: UUID,
        policy_version_id: UUID,
        expected_policy_version: int,
    ) -> TenantPolicy | None:
        result = await self._session.execute(
            update(TenantPolicy)
            .where(
                TenantPolicy.tenant_id == tenant_id,
                TenantPolicy.policy_id == policy_id,
                TenantPolicy.pending_policy_version_id == policy_version_id,
                TenantPolicy.version == expected_policy_version,
            )
            .values(
                current_policy_version_id=policy_version_id,
                pending_policy_version_id=None,
                version=TenantPolicy.version + 1,
            )
            .returning(TenantPolicy)
        )
        return result.scalar_one_or_none()
