"""Database-backed authorization for trusted human actors."""

from __future__ import annotations

from uuid import UUID

from app.repositories.security_repository import SecurityRepository
from app.security.permissions import Permission
from app.security.policy import has_base_permission
from app.security.types import ActorType, AuthorizedActor, ResourceType


class ActorResolutionError(PermissionError):
    """Raised when the token identity has no active tenant membership."""


class PermissionDeniedError(PermissionError):
    """Raised when an active actor lacks a required permission."""


class AuthorizationService:
    """Resolve current grants from PostgreSQL for every authorization decision."""

    def __init__(self, repository: SecurityRepository) -> None:
        self.repository = repository

    async def resolve_human_actor(
        self, *, user_id: UUID, tenant_id: UUID, correlation_id: str
    ) -> AuthorizedActor:
        membership = await self.repository.get_active_membership_context(
            user_id=user_id, tenant_id=tenant_id
        )
        if membership is None:
            raise ActorResolutionError("active tenant membership is required")
        return AuthorizedActor(
            actor_id=membership.user_id,
            actor_type=ActorType.HUMAN,
            user_id=membership.user_id,
            tenant_id=membership.tenant_id,
            membership_id=membership.membership_id,
            roles=membership.roles,
            direct_permissions=membership.direct_permissions,
            correlation_id=correlation_id,
        )

    def require(
        self,
        *,
        actor: AuthorizedActor,
        permission: Permission,
        resource_type: ResourceType | None = None,
        resource_id: UUID | None = None,
    ) -> None:
        """Check a closed permission vocabulary; resource scope arrives in Task 6."""
        del resource_type, resource_id
        if not has_base_permission(actor, permission):
            raise PermissionDeniedError(f"missing permission: {permission.value}")
