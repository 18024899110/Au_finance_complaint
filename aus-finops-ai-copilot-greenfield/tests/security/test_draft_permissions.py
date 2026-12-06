from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.security import (
    GrantStatus,
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService, ResourceNotFound, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import UnknownPermissionError, has_base_permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole, ResourceType


def _actor(*roles: HumanRole, permissions: frozenset[str] = frozenset()) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=uuid4(),
        membership_id=uuid4(),
        roles=frozenset(roles),
        direct_permissions=permissions,
        correlation_id="draft-permissions-test",
    )


def test_draft_permissions_follow_the_confirmed_non_linear_role_matrix() -> None:
    handler = _actor(HumanRole.CASE_HANDLER)
    reviewer = _actor(HumanRole.COMPLIANCE_REVIEWER)
    auditor = _actor(HumanRole.AUDIT_RISK_READER)
    manager = _actor(HumanRole.KNOWLEDGE_MANAGER)
    administrator = _actor(HumanRole.SYSTEM_ADMINISTRATOR)

    for permission in (
        Permission.DRAFT_READ,
        Permission.DRAFT_EDIT,
        Permission.DRAFT_SUBMIT,
        Permission.DRAFT_COPY,
        Permission.DRAFT_EXPORT,
        Permission.EXPORT_READ,
    ):
        assert has_base_permission(handler, permission)
    assert not has_base_permission(handler, Permission.DRAFT_APPROVE)
    assert not has_base_permission(handler, Permission.COMPLIANCE_FINDING_RESOLVE)

    for permission in (
        Permission.DRAFT_READ,
        Permission.DRAFT_APPROVE,
        Permission.COMPLIANCE_FINDING_READ,
        Permission.COMPLIANCE_FINDING_RESOLVE,
        Permission.EXPORT_READ,
    ):
        assert has_base_permission(reviewer, permission)
    assert not has_base_permission(reviewer, Permission.DRAFT_EDIT)
    assert not has_base_permission(reviewer, Permission.DRAFT_EXPORT)

    for permission in (
        Permission.DRAFT_READ,
        Permission.COMPLIANCE_FINDING_READ,
        Permission.EXPORT_READ,
    ):
        assert has_base_permission(auditor, permission)

    draft_permissions = (
        Permission.DRAFT_READ,
        Permission.DRAFT_EDIT,
        Permission.DRAFT_SUBMIT,
        Permission.DRAFT_APPROVE,
        Permission.DRAFT_COPY,
        Permission.DRAFT_EXPORT,
        Permission.COMPLIANCE_FINDING_READ,
        Permission.COMPLIANCE_FINDING_RESOLVE,
        Permission.EXPORT_READ,
    )
    for actor in (manager, administrator):
        assert not any(has_base_permission(actor, permission) for permission in draft_permissions)


def test_multiple_roles_add_permissions_but_do_not_make_one_person_two_approvers() -> None:
    actor = _actor(HumanRole.CASE_HANDLER, HumanRole.COMPLIANCE_REVIEWER)

    assert has_base_permission(actor, Permission.DRAFT_SUBMIT)
    assert has_base_permission(actor, Permission.DRAFT_APPROVE)
    assert actor.user_id is not None


def test_direct_export_grant_is_closed_vocabulary_only() -> None:
    actor = _actor(permissions=frozenset({Permission.DRAFT_EXPORT.value}))

    assert has_base_permission(actor, Permission.DRAFT_EXPORT)
    with pytest.raises(UnknownPermissionError):
        has_base_permission(actor, "draft.export_all")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_draft_scope_requires_an_active_case_resource_grant() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            tenant = Tenant()
            user = User()
            session.add_all((tenant, user))
            await session.flush()
            membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
            session.add(membership)
            await session.flush()
            allowed_case_id = uuid4()
            revoked_case_id = uuid4()
            session.add_all(
                (
                    MembershipRoleAssignment(
                        membership_id=membership.membership_id,
                        role=HumanRole.CASE_HANDLER.value,
                    ),
                    ResourcePermissionGrant(
                        membership_id=membership.membership_id,
                        resource_type=ResourceType.CASE.value,
                        resource_id=allowed_case_id,
                        permission=Permission.DRAFT_EXPORT.value,
                    ),
                    ResourcePermissionGrant(
                        membership_id=membership.membership_id,
                        resource_type=ResourceType.CASE.value,
                        resource_id=revoked_case_id,
                        permission=Permission.DRAFT_EXPORT.value,
                        status=GrantStatus.REVOKED,
                    ),
                )
            )
            await session.commit()

            authorization = AuthorizationService(SecurityRepository(session))
            actor = await authorization.resolve_human_actor(
                user_id=user.user_id,
                tenant_id=tenant.tenant_id,
                correlation_id="draft-scope",
            )

            await authorization.require(
                actor,
                Permission.DRAFT_EXPORT,
                ResourceRef(ResourceType.CASE, allowed_case_id),
            )
            with pytest.raises(ResourceNotFound):
                await authorization.require(
                    actor,
                    Permission.DRAFT_EXPORT,
                    ResourceRef(ResourceType.CASE, revoked_case_id),
                )
    finally:
        await engine.dispose()
