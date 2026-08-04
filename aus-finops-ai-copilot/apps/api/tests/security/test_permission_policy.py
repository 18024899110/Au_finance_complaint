"""Behavioral tests for the deterministic non-linear permission policy."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import FrozenInstanceError
from uuid import uuid4

import pytest
from app.security.permissions import Permission
from app.security.policy import (
    ROLE_PERMISSIONS,
    NonHumanApprovalActorError,
    UnknownPermissionError,
    has_base_permission,
    require_human_actor,
)
from app.security.types import ActorType, AuthorizedActor, HumanRole


def make_actor(
    *,
    actor_type: ActorType = ActorType.HUMAN,
    roles: frozenset[HumanRole] = frozenset(),
    direct_permissions: frozenset[str] = frozenset(),
) -> AuthorizedActor:
    user_id = uuid4() if actor_type is ActorType.HUMAN else None
    membership_id = uuid4() if actor_type is ActorType.HUMAN else None
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=actor_type,
        user_id=user_id,
        tenant_id=uuid4(),
        membership_id=membership_id,
        roles=roles,
        direct_permissions=direct_permissions,
        correlation_id="test-correlation-id",
    )


def test_policy_defines_five_independent_human_roles() -> None:
    assert set(ROLE_PERMISSIONS) == set(HumanRole)
    assert len(ROLE_PERMISSIONS) == 5
    assert all(isinstance(grants, frozenset) for grants in ROLE_PERMISSIONS.values())
    assert len(set(ROLE_PERMISSIONS.values())) == 5


def test_shared_actor_factory_builds_immutable_multi_role_actor(
    make_actor: Callable[..., AuthorizedActor],
) -> None:
    actor = make_actor(
        roles=frozenset({HumanRole.CASE_HANDLER, HumanRole.COMPLIANCE_REVIEWER})
    )

    assert actor.actor_type is ActorType.HUMAN
    assert actor.user_id is not None
    assert actor.membership_id is not None
    assert actor.roles == frozenset(
        {HumanRole.CASE_HANDLER, HumanRole.COMPLIANCE_REVIEWER}
    )


@pytest.mark.parametrize(
    "permission",
    [
        Permission.CASE_READ,
        Permission.ATTACHMENT_READ,
        Permission.REVIEW_READ,
        Permission.AUDIT_READ_CASE,
    ],
)
def test_system_administrator_has_no_default_case_content_access(
    permission: Permission,
) -> None:
    actor = make_actor(roles=frozenset({HumanRole.SYSTEM_ADMINISTRATOR}))

    assert not has_base_permission(actor, permission)


@pytest.mark.parametrize(
    "permission",
    [
        Permission.REVIEW_READ,
        Permission.REVIEW_SUBMIT,
        Permission.POLICY_APPROVE,
        Permission.TENANT_IDENTITY_MANAGE,
        Permission.TENANT_KILL_SWITCH_ENGAGE,
    ],
)
def test_case_handler_does_not_inherit_other_role_capabilities(permission: Permission) -> None:
    actor = make_actor(roles=frozenset({HumanRole.CASE_HANDLER}))

    assert not has_base_permission(actor, permission)


@pytest.mark.parametrize(
    "permission",
    [
        Permission.CASE_ASSIGN,
        Permission.CASE_REASSIGN,
        Permission.CASE_ESCALATE,
        Permission.RECORDS_LEGAL_HOLD_ISSUE,
        Permission.RECORDS_LEGAL_HOLD_RELEASE,
        Permission.PLATFORM_KILL_SWITCH_ENGAGE,
        Permission.PLATFORM_KILL_SWITCH_RESTORE,
    ],
)
def test_independent_sensitive_permissions_are_not_implied_by_any_role(
    permission: Permission,
) -> None:
    for role in HumanRole:
        actor = make_actor(roles=frozenset({role}))
        assert not has_base_permission(actor, permission)


def test_direct_permission_is_checked_separately_from_role_permissions() -> None:
    actor = make_actor(
        roles=frozenset({HumanRole.CASE_HANDLER}),
        direct_permissions=frozenset({Permission.CASE_ASSIGN.value}),
    )

    assert has_base_permission(actor, Permission.CASE_ASSIGN)
    assert not has_base_permission(actor, Permission.RECORDS_LEGAL_HOLD_ISSUE)


def test_unknown_permission_fails_closed() -> None:
    actor = make_actor(roles=frozenset({HumanRole.CASE_HANDLER}))

    with pytest.raises(UnknownPermissionError, match="unsupported.permission"):
        has_base_permission(actor, "unsupported.permission")


@pytest.mark.parametrize(
    "actor_type",
    [ActorType.SERVICE_ACCOUNT, ActorType.AGENT, ActorType.SYSTEM],
)
def test_non_human_actor_cannot_approve(actor_type: ActorType) -> None:
    actor = make_actor(
        actor_type=actor_type,
        roles=frozenset({HumanRole.SYSTEM_ADMINISTRATOR}),
    )

    with pytest.raises(NonHumanApprovalActorError):
        require_human_actor(actor)


def test_multi_role_actor_uses_immutable_union_without_rank() -> None:
    actor = make_actor(
        roles=frozenset(
            {
                HumanRole.CASE_HANDLER,
                HumanRole.COMPLIANCE_REVIEWER,
            }
        )
    )

    assert has_base_permission(actor, Permission.CASE_CREATE)
    assert has_base_permission(actor, Permission.REVIEW_SUBMIT)
    with pytest.raises(AttributeError):
        actor.roles.add(HumanRole.SYSTEM_ADMINISTRATOR)  # type: ignore[attr-defined]
    with pytest.raises(FrozenInstanceError):
        actor.correlation_id = "changed"  # type: ignore[misc]


def test_permission_vocabulary_has_no_wildcard() -> None:
    assert "*" not in {permission.value for permission in Permission}
