from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.security import (
    ApprovalRequest,
    GrantStatus,
    MembershipRoleAssignment,
    MembershipStatus,
    PermissionGrant,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)


@dataclass(frozen=True, slots=True)
class MembershipContext:
    membership_id: UUID
    display_name: str
    roles: frozenset[str]
    permissions: frozenset[str]


@dataclass(frozen=True, slots=True)
class ResourceGrantRecord:
    resource_type: str
    resource_id: UUID
    permission: str


class SecurityRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SecurityRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、user_id、tenant_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 SecurityRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 MembershipContext | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_active_membership_context(
        self, *, user_id: UUID, tenant_id: UUID
    ) -> MembershipContext | None:
        membership_row = (
            await self._session.execute(
                select(TenantMembership, User.display_name)
                .join(User, User.user_id == TenantMembership.user_id)
                .join(Tenant, Tenant.tenant_id == TenantMembership.tenant_id)
                .where(
                    TenantMembership.user_id == user_id,
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.status == MembershipStatus.ACTIVE,
                    User.status == "active",
                    Tenant.status == "active",
                )
            )
        ).one_or_none()
        if membership_row is None:
            return None
        membership, display_name = membership_row

        now = datetime.now().astimezone()
        roles = frozenset(
            (
                await self._session.scalars(
                    select(MembershipRoleAssignment.role).where(
                        MembershipRoleAssignment.membership_id == membership.membership_id,
                        MembershipRoleAssignment.status == GrantStatus.ACTIVE,
                    )
                )
            ).all()
        )
        permissions = frozenset(
            (
                await self._session.scalars(
                    select(PermissionGrant.permission).where(
                        PermissionGrant.membership_id == membership.membership_id,
                        PermissionGrant.status == GrantStatus.ACTIVE,
                        or_(PermissionGrant.expires_at.is_(None), PermissionGrant.expires_at > now),
                    )
                )
            ).all()
        )
        return MembershipContext(membership.membership_id, display_name, roles, permissions)

    # 1. 输入：调用方传入的 self、membership_id、permission。
    # 2. 逻辑：按范围列出目标记录，并遵守 SecurityRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ResourceGrantRecord, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_active_resource_grants(
        self, *, membership_id: UUID, permission: str
    ) -> tuple[ResourceGrantRecord, ...]:
        now = datetime.now().astimezone()
        grants = (
            await self._session.execute(
                select(
                    ResourcePermissionGrant.resource_type,
                    ResourcePermissionGrant.resource_id,
                    ResourcePermissionGrant.permission,
                ).where(
                    ResourcePermissionGrant.membership_id == membership_id,
                    ResourcePermissionGrant.permission == permission,
                    ResourcePermissionGrant.status == GrantStatus.ACTIVE,
                    or_(
                        ResourcePermissionGrant.expires_at.is_(None),
                        ResourcePermissionGrant.expires_at > now,
                    ),
                )
            )
        ).all()
        return tuple(ResourceGrantRecord(*row) for row in grants)

    # 1. 输入：调用方传入的 self、request_id、tenant_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SecurityRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ApprovalRequest | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_approval_request(
        self, *, request_id: UUID, tenant_id: UUID
    ) -> ApprovalRequest | None:
        return (
            await self._session.execute(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.request_id == request_id, ApprovalRequest.tenant_id == tenant_id
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

    # 1. 输入：调用方传入的 self、membership_id、resource_type、permission。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SecurityRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Select[tuple[UUID]]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def authorized_resource_ids(
        self, *, membership_id: UUID, resource_type: str, permission: str
    ) -> Select[tuple[UUID]]:
        now = datetime.now().astimezone()
        return select(ResourcePermissionGrant.resource_id).where(
            ResourcePermissionGrant.membership_id == membership_id,
            ResourcePermissionGrant.resource_type == resource_type,
            ResourcePermissionGrant.permission == permission,
            ResourcePermissionGrant.status == GrantStatus.ACTIVE,
            and_(
                or_(
                    ResourcePermissionGrant.expires_at.is_(None),
                    ResourcePermissionGrant.expires_at > now,
                )
            ),
        )
