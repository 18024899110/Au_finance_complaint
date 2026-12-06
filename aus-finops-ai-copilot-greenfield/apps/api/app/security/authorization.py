from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Select

from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied, has_base_permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole, ResourceType


@dataclass(frozen=True, slots=True)
class ResourceRef:
    resource_type: ResourceType
    resource_id: UUID


class ResourceNotFound(AuthorizationDenied):
    """Use for scoped reads so callers cannot enumerate resources."""


class AuthorizationService:
    # 1. 输入：调用方传入的 self、repository。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AuthorizationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, repository: SecurityRepository) -> None:
        self._repository = repository

    # 1. 输入：调用方传入的 self、user_id、tenant_id、correlation_id。
    # 2. 逻辑：解析并确定领域结论，并遵守 AuthorizationService 所属的业务约束。
    # 3. 输出：返回签名约定的 AuthorizedActor；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def resolve_human_actor(
        self, *, user_id: UUID, tenant_id: UUID, correlation_id: str
    ) -> AuthorizedActor:
        context = await self._repository.get_active_membership_context(
            user_id=user_id, tenant_id=tenant_id
        )
        if context is None:
            raise AuthorizationDenied("No active tenant membership")
        try:
            roles = frozenset(HumanRole(role) for role in context.roles)
        except ValueError as error:
            raise AuthorizationDenied("Membership contains an unknown role") from error
        return AuthorizedActor(
            actor_id=user_id,
            actor_type=ActorType.HUMAN,
            user_id=user_id,
            tenant_id=tenant_id,
            membership_id=context.membership_id,
            roles=roles,
            direct_permissions=context.permissions,
            correlation_id=correlation_id,
            display_name=context.display_name,
        )

    # 1. 输入：调用方传入的 self、actor、permission、resource。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 AuthorizationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def require(
        self,
        actor: AuthorizedActor,
        permission: Permission,
        resource: ResourceRef | None = None,
    ) -> None:
        if not has_base_permission(actor, permission):
            raise AuthorizationDenied(f"Permission denied: {permission}")
        if resource is None:
            return
        if actor.membership_id is None:
            raise ResourceNotFound("Resource not found")
        grants = await self._repository.list_active_resource_grants(
            membership_id=actor.membership_id, permission=permission.value
        )
        if any(
            grant.resource_type == resource.resource_type.value
            and grant.resource_id == resource.resource_id
            for grant in grants
        ):
            return
        raise ResourceNotFound("Resource not found")

    # 1. 输入：调用方传入的 self、actor。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AuthorizationService 所属的业务约束。
    # 3. 输出：返回签名约定的 Select[tuple[UUID]]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def authorized_case_ids(self, actor: AuthorizedActor) -> Select[tuple[UUID]]:
        return self.authorized_resource_ids(
            actor=actor,
            resource_type=ResourceType.CASE,
            permission=Permission.CASE_READ,
        )

    # 1. 输入：调用方传入的 self、actor、resource_type、permission。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AuthorizationService 所属的业务约束。
    # 3. 输出：返回签名约定的 Select[tuple[UUID]]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def authorized_resource_ids(
        self,
        *,
        actor: AuthorizedActor,
        resource_type: ResourceType,
        permission: Permission,
    ) -> Select[tuple[UUID]]:
        if actor.membership_id is None or not has_base_permission(actor, permission):
            raise ResourceNotFound("Resource scope unavailable")
        return self._repository.authorized_resource_ids(
            membership_id=actor.membership_id,
            resource_type=resource_type.value,
            permission=permission.value,
        )
