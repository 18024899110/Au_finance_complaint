"""Explicit non-linear role policy and fail-closed permission helpers."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from app.security.permissions import Permission
from app.security.types import ActorType, AuthorizedActor, HumanRole


class UnknownPermissionError(ValueError):
    """Raised when a caller requests a permission outside the closed vocabulary."""


class NonHumanApprovalActorError(PermissionError):
    """Raised when an Agent, service account, or system identity attempts approval."""


_ROLE_PERMISSIONS: Final[dict[HumanRole, frozenset[Permission]]] = {
    HumanRole.CASE_HANDLER: frozenset(
        {
            Permission.CASE_CREATE,
            Permission.CASE_READ,
            Permission.CASE_UPDATE,
            Permission.CASE_RUN,
            Permission.ATTACHMENT_UPLOAD,
            Permission.ATTACHMENT_READ,
        }
    ),
    HumanRole.COMPLIANCE_REVIEWER: frozenset(
        {
            Permission.CASE_READ,
            Permission.ATTACHMENT_READ,
            Permission.REVIEW_READ,
            Permission.REVIEW_SUBMIT,
            Permission.POLICY_READ,
            Permission.POLICY_APPROVE,
        }
    ),
    HumanRole.KNOWLEDGE_MANAGER: frozenset(
        {
            Permission.POLICY_UPLOAD,
            Permission.POLICY_READ,
        }
    ),
    HumanRole.SYSTEM_ADMINISTRATOR: frozenset(
        {
            Permission.AUDIT_READ_OPERATIONAL,
            Permission.OPERATIONS_METRICS_READ,
            Permission.TENANT_CONFIG_READ,
            Permission.TENANT_CONFIG_MANAGE,
            Permission.TENANT_IDENTITY_READ,
            Permission.TENANT_IDENTITY_MANAGE,
            Permission.TENANT_KILL_SWITCH_ENGAGE,
            Permission.TENANT_KILL_SWITCH_RESTORE,
        }
    ),
    HumanRole.AUDIT_RISK_READER: frozenset(
        {
            Permission.AUDIT_READ_OPERATIONAL,
            Permission.AUDIT_READ_CASE,
            Permission.OPERATIONS_METRICS_READ,
        }
    ),
}

ROLE_PERMISSIONS: Mapping[HumanRole, frozenset[Permission]] = MappingProxyType(
    _ROLE_PERMISSIONS
)


def _known_permission(permission: Permission | str) -> Permission:
    try:
        return Permission(permission)
    except ValueError as exc:
        raise UnknownPermissionError(str(permission)) from exc


def has_base_permission(actor: AuthorizedActor, permission: Permission | str) -> bool:
    """Check role and direct grants without applying resource-scope policy."""
    known_permission = _known_permission(permission)
    if known_permission.value in actor.direct_permissions:
        return True
    if actor.actor_type is not ActorType.HUMAN:
        return False
    return any(known_permission in ROLE_PERMISSIONS[role] for role in actor.roles)


def require_human_actor(actor: AuthorizedActor) -> None:
    """Require a database-backed human membership for an approval operation."""
    if (
        actor.actor_type is not ActorType.HUMAN
        or actor.user_id is None
        or actor.membership_id is None
    ):
        raise NonHumanApprovalActorError("approval requires an active human membership")
