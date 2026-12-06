from uuid import uuid4

import pytest

from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import (
    AuthorizationDenied,
    UnknownPermissionError,
    has_base_permission,
    require_human_actor,
)
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole


def make_actor(
    *roles: HumanRole, permissions: frozenset[Permission] = frozenset()
) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=uuid4(),
        membership_id=uuid4(),
        roles=frozenset(roles),
        direct_permissions=permissions,
        correlation_id="test-correlation",
    )


def test_system_administrator_has_no_default_case_access() -> None:
    actor = make_actor(HumanRole.SYSTEM_ADMINISTRATOR)

    assert not has_base_permission(actor, Permission.CASE_READ)
    assert not has_base_permission(actor, Permission.ATTACHMENT_READ)
    assert not has_base_permission(actor, Permission.REVIEW_READ)
    assert not has_base_permission(actor, Permission.AUDIT_READ_CASE)
    assert has_base_permission(actor, Permission.TENANT_CONFIG_MANAGE)


def test_roles_are_independent_and_direct_grants_are_explicit() -> None:
    handler = make_actor(HumanRole.CASE_HANDLER)
    reviewer = make_actor(HumanRole.COMPLIANCE_REVIEWER)
    privileged_handler = make_actor(
        HumanRole.CASE_HANDLER, permissions=frozenset({Permission.CASE_ASSIGN})
    )

    assert has_base_permission(handler, Permission.CASE_CREATE)
    assert not has_base_permission(handler, Permission.REVIEW_SUBMIT)
    assert has_base_permission(reviewer, Permission.REVIEW_SUBMIT)
    assert not has_base_permission(handler, Permission.CASE_ASSIGN)
    assert has_base_permission(privileged_handler, Permission.CASE_ASSIGN)


def test_unknown_permission_fails_closed() -> None:
    actor = make_actor(HumanRole.CASE_HANDLER)

    with pytest.raises(UnknownPermissionError):
        has_base_permission(actor, "case.wildcard")  # type: ignore[arg-type]


def test_only_humans_may_approve() -> None:
    actor = make_actor(HumanRole.SYSTEM_ADMINISTRATOR)
    service = AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.SERVICE_ACCOUNT,
        user_id=None,
        tenant_id=actor.tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="test-correlation",
    )

    require_human_actor(actor)
    with pytest.raises(AuthorizationDenied):
        require_human_actor(service)
