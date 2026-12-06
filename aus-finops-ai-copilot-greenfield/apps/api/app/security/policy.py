from collections.abc import Mapping

from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole


class AuthorizationDenied(PermissionError):
    """Raised when a deterministic authorization rule rejects an action."""


class UnknownPermissionError(ValueError):
    """Raised for a permission outside the closed platform vocabulary."""


ROLE_PERMISSIONS: Mapping[HumanRole, frozenset[Permission]] = {
    HumanRole.CASE_HANDLER: frozenset(
        {
            Permission.CASE_CREATE,
            Permission.CASE_READ,
            Permission.CASE_UPDATE,
            Permission.CASE_RUN,
            Permission.ATTACHMENT_UPLOAD,
            Permission.ATTACHMENT_READ,
            Permission.ATTACHMENT_REPROCESS,
            Permission.ATTACHMENT_QUARANTINE_REQUEST_RELEASE,
            Permission.EVIDENCE_READ,
            Permission.DRAFT_READ,
            Permission.DRAFT_EDIT,
            Permission.DRAFT_SUBMIT,
            Permission.DRAFT_COPY,
            Permission.DRAFT_EXPORT,
            Permission.EXPORT_READ,
        }
    ),
    HumanRole.COMPLIANCE_REVIEWER: frozenset(
        {
            Permission.REVIEW_READ,
            Permission.REVIEW_SUBMIT,
            Permission.POLICY_READ,
            Permission.POLICY_APPROVE,
            Permission.OFFICIAL_SNAPSHOT_READ,
            Permission.OFFICIAL_SNAPSHOT_REVIEW,
            Permission.OFFICIAL_AUTHORITY_SCOPE_APPROVE,
            Permission.ATTACHMENT_QUARANTINE_REVIEW,
            Permission.EVIDENCE_READ,
            Permission.EVIDENCE_ATTEST,
            Permission.DRAFT_READ,
            Permission.DRAFT_APPROVE,
            Permission.COMPLIANCE_FINDING_READ,
            Permission.COMPLIANCE_FINDING_RESOLVE,
            Permission.EXPORT_READ,
            Permission.EXPERIENCE_PRIVACY_READ,
            Permission.EXPERIENCE_PRIVACY_REVIEW,
            Permission.EXPERIENCE_SUSPEND,
            Permission.EXPERIENCE_WITHDRAW,
        }
    ),
    HumanRole.KNOWLEDGE_MANAGER: frozenset(
        {
            Permission.POLICY_UPLOAD,
            Permission.POLICY_READ,
            Permission.POLICY_REPROCESS_LEGACY,
            Permission.SEARCH_COLLECTION_READ,
            Permission.SEARCH_COLLECTION_PROPOSE_ACTIVATION,
            Permission.SEARCH_COLLECTION_APPROVE_ACTIVATION,
            Permission.OFFICIAL_AUTHORITY_SCOPE_PROPOSE,
            Permission.EXPERIENCE_KNOWLEDGE_READ,
            Permission.EXPERIENCE_KNOWLEDGE_PUBLISH,
            Permission.EXPERIENCE_SUSPEND,
            Permission.EXPERIENCE_WITHDRAW,
            Permission.EXPERIENCE_COLLECTION_ACTIVATE,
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
            Permission.OFFICIAL_SOURCE_READ_METADATA,
            Permission.OFFICIAL_SOURCE_PROPOSE,
            Permission.OFFICIAL_SOURCE_APPROVE,
            Permission.OFFICIAL_SOURCE_SUSPEND,
            Permission.SEARCH_COLLECTION_READ,
            Permission.EXPERIENCE_FEATURE_READ,
            Permission.EXPERIENCE_FEATURE_MANAGE,
        }
    ),
    HumanRole.AUDIT_RISK_READER: frozenset(
        {
            Permission.AUDIT_READ_OPERATIONAL,
            Permission.AUDIT_READ_CASE,
            Permission.OPERATIONS_METRICS_READ,
            Permission.EVIDENCE_READ,
            Permission.DRAFT_READ,
            Permission.COMPLIANCE_FINDING_READ,
            Permission.EXPORT_READ,
            Permission.EXPERIENCE_AUDIT_READ,
        }
    ),
}


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Permission；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _permission(value: Permission | str) -> Permission:
    try:
        return Permission(value)
    except ValueError as error:
        raise UnknownPermissionError(f"Unknown permission: {value}") from error


# 1. 输入：调用方传入的 actor、permission。
# 2. 逻辑：判断目标状态或关系是否存在，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def has_base_permission(actor: AuthorizedActor, permission: Permission | str) -> bool:
    requested = _permission(permission)
    if requested.value in actor.direct_permissions:
        return True
    return any(requested in ROLE_PERMISSIONS[role] for role in actor.roles)


# 1. 输入：调用方传入的 actor。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def require_human_actor(actor: AuthorizedActor) -> None:
    if (
        actor.actor_type is not ActorType.HUMAN
        or actor.user_id is None
        or actor.membership_id is None
    ):
        raise AuthorizationDenied("A human actor with active membership is required")


# 1. 输入：调用方传入的 actor。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def require_collection_activation_executor(actor: AuthorizedActor) -> None:
    if actor.actor_type is not ActorType.SERVICE_ACCOUNT or not has_base_permission(
        actor, Permission.SEARCH_COLLECTION_EXECUTE_ACTIVATION
    ):
        raise AuthorizationDenied("A collection-admin service account is required")
