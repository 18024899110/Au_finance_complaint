"""Explicit tenant-scoped projections for authorization decisions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.security import (
    ApprovalRequest,
    MembershipRoleAssignment,
    PermissionGrant,
    ResourcePermissionGrant,
    TenantMembership,
)
from app.models.user import User
from app.security.permissions import Permission
from app.security.types import HumanRole, ResourceType


@dataclass(frozen=True, slots=True)
class MembershipContext:
    membership_id: UUID
    user_id: UUID
    tenant_id: UUID
    membership_version: int
    roles: frozenset[HumanRole]
    direct_permissions: frozenset[str]


@dataclass(frozen=True, slots=True)
class ResourceGrantRecord:
    grant_id: UUID
    membership_id: UUID
    resource_type: ResourceType
    resource_id: UUID
    permission: str
    version: int
    expires_at: datetime | None


class SecurityRepository:
    """Authorization reads without generic identifier lookups or lazy relations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_active_membership_context(
        self, *, user_id: UUID, tenant_id: UUID
    ) -> MembershipContext | None:
        membership_result = await self.session.execute(
            select(TenantMembership)
            .join(User, User.user_id == TenantMembership.user_id)
            .where(
                TenantMembership.user_id == user_id,
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.status == "active",
                User.is_active.is_(True),
            )
        )
        membership = membership_result.scalar_one_or_none()
        if membership is None:
            return None

        role_result = await self.session.execute(
            select(MembershipRoleAssignment.role).where(
                MembershipRoleAssignment.membership_id == membership.membership_id,
                MembershipRoleAssignment.status == "active",
            )
        )
        grant_result = await self.session.execute(
            select(PermissionGrant.permission).where(
                PermissionGrant.membership_id == membership.membership_id,
                PermissionGrant.status == "active",
                or_(PermissionGrant.expires_at.is_(None), PermissionGrant.expires_at > func.now()),
            )
        )
        return MembershipContext(
            membership_id=membership.membership_id,
            user_id=membership.user_id,
            tenant_id=membership.tenant_id,
            membership_version=membership.version,
            roles=frozenset(HumanRole(role) for role in role_result.scalars().all()),
            direct_permissions=frozenset(grant_result.scalars().all()),
        )

    async def list_active_resource_grants(
        self, *, membership_id: UUID, permission: Permission
    ) -> list[ResourceGrantRecord]:
        result = await self.session.execute(
            select(ResourcePermissionGrant).where(
                ResourcePermissionGrant.membership_id == membership_id,
                ResourcePermissionGrant.permission == permission.value,
                ResourcePermissionGrant.status == "active",
                or_(ResourcePermissionGrant.expires_at.is_(None), ResourcePermissionGrant.expires_at > func.now()),
            )
        )
        return [
            ResourceGrantRecord(
                grant_id=grant.grant_id,
                membership_id=grant.membership_id,
                resource_type=ResourceType(grant.resource_type),
                resource_id=grant.resource_id,
                permission=grant.permission,
                version=grant.version,
                expires_at=grant.expires_at,
            )
            for grant in result.scalars().all()
        ]

    async def lock_approval_request(
        self, *, request_id: UUID, tenant_id: UUID
    ) -> ApprovalRequest | None:
        result = await self.session.execute(
            select(ApprovalRequest)
            .where(ApprovalRequest.request_id == request_id, ApprovalRequest.tenant_id == tenant_id)
            .with_for_update()
        )
        return result.scalar_one_or_none()
