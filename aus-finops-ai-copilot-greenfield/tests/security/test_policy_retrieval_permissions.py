from uuid import uuid4

import pytest

from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import (
    AuthorizationDenied,
    has_base_permission,
    require_collection_activation_executor,
)
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole


def _actor(
    *,
    actor_type: ActorType = ActorType.HUMAN,
    roles: frozenset[HumanRole] = frozenset(),
    permissions: frozenset[str] = frozenset(),
) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=actor_type,
        user_id=uuid4() if actor_type is ActorType.HUMAN else None,
        tenant_id=uuid4(),
        membership_id=uuid4() if actor_type is ActorType.HUMAN else None,
        roles=roles,
        direct_permissions=permissions,
        correlation_id="policy-permission-test",
    )


def test_policy_and_collection_permissions_preserve_role_boundaries() -> None:
    manager = _actor(roles=frozenset({HumanRole.KNOWLEDGE_MANAGER}))
    reviewer = _actor(roles=frozenset({HumanRole.COMPLIANCE_REVIEWER}))
    administrator = _actor(roles=frozenset({HumanRole.SYSTEM_ADMINISTRATOR}))

    assert has_base_permission(manager, Permission.POLICY_REPROCESS_LEGACY)
    assert has_base_permission(manager, Permission.SEARCH_COLLECTION_PROPOSE_ACTIVATION)
    assert has_base_permission(manager, Permission.SEARCH_COLLECTION_APPROVE_ACTIVATION)
    assert has_base_permission(reviewer, Permission.OFFICIAL_SNAPSHOT_REVIEW)
    assert not has_base_permission(reviewer, Permission.SEARCH_COLLECTION_EXECUTE_ACTIVATION)
    assert has_base_permission(administrator, Permission.OFFICIAL_SOURCE_PROPOSE)
    assert not has_base_permission(administrator, Permission.POLICY_READ)
    assert not has_base_permission(administrator, Permission.CASE_READ)


def test_only_a_collection_admin_service_account_can_execute_alias_switches() -> None:
    service = _actor(
        actor_type=ActorType.SERVICE_ACCOUNT,
        permissions=frozenset({Permission.SEARCH_COLLECTION_EXECUTE_ACTIVATION.value}),
    )
    require_collection_activation_executor(service)

    with pytest.raises(AuthorizationDenied):
        require_collection_activation_executor(
            _actor(roles=frozenset({HumanRole.KNOWLEDGE_MANAGER}))
        )
