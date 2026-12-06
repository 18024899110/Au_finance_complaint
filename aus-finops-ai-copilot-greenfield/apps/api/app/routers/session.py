# ruff: noqa: B008
"""Local-development-only session projection for the Web BFF boundary."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.config import Settings, get_settings
from apps.api.app.db.session import get_session
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.session import SessionProjection
from apps.api.app.security.authentication import (
    AccessTokenClaims,
    AuthenticationError,
    decode_access_token_claims,
)
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import has_base_permission
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.account_authentication_service import (
    AccountAuthenticationError,
    AccountAuthenticationService,
)

router = APIRouter(tags=["session"])
_bearer = HTTPBearer(auto_error=False)

_PERMISSION_CAPABILITIES: dict[Permission, str] = {
    Permission.CASE_CREATE: "case.create",
    Permission.CASE_READ: "case.read",
    Permission.CASE_RUN: "conversation.turn.create",
    Permission.ATTACHMENT_UPLOAD: "attachment.upload",
    Permission.ATTACHMENT_REPROCESS: "attachment.reprocess",
    Permission.EVIDENCE_READ: "evidence.read",
    Permission.EVIDENCE_ATTEST: "evidence.review",
    Permission.DRAFT_READ: "draft.read",
    Permission.DRAFT_EDIT: "draft.edit",
    Permission.DRAFT_SUBMIT: "draft.submit",
    Permission.DRAFT_APPROVE: "draft.approve",
    Permission.DRAFT_COPY: "draft.copy",
    Permission.DRAFT_EXPORT: "draft.export",
    Permission.POLICY_UPLOAD: "policy.upload",
    Permission.POLICY_READ: "policy.read",
    Permission.POLICY_APPROVE: "policy.review",
    Permission.OFFICIAL_SOURCE_READ_METADATA: "official_source.read_metadata",
    Permission.OFFICIAL_SOURCE_PROPOSE: "official_source.manage",
    Permission.OFFICIAL_SOURCE_APPROVE: "official_source.manage",
    Permission.OFFICIAL_SOURCE_SUSPEND: "official_source.manage",
    Permission.TENANT_CONFIG_READ: "tenant.config.read",
    Permission.TENANT_CONFIG_MANAGE: "configuration.manage",
    Permission.TENANT_KILL_SWITCH_ENGAGE: "kill_switch.engage",
    Permission.AUDIT_READ_OPERATIONAL: "audit.read",
    Permission.AUDIT_READ_CASE: "audit.read",
    Permission.REVIEW_READ: "review.read",
    Permission.REVIEW_SUBMIT: "review.submit",
    Permission.SEARCH_COLLECTION_PROPOSE_ACTIVATION: "experience.collection.activate",
}


# 1. 输入：HTTP 调用方传入的 actor，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 tuple[str, ...]；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def _capabilities(actor: AuthorizedActor) -> tuple[str, ...]:
    values = {
        capability
        for permission, capability in _PERMISSION_CAPABILITIES.items()
        if has_base_permission(actor, permission)
    }
    return tuple(sorted(values))


# 1. 输入：HTTP 调用方传入的 credentials、settings，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AccessTokenClaims；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def _claims_or_unauthorized(
    credentials: HTTPAuthorizationCredentials | None, settings: Settings
) -> AccessTokenClaims:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication_required"
        )
    try:
        return decode_access_token_claims(credentials.credentials, settings)
    except AuthenticationError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication_required"
        ) from None


# 1. 输入：HTTP 调用方传入的 request、session、settings，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 tuple[AccessTokenClaims, AuthorizedActor] | None；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _session_actor(
    request: Request, session: AsyncSession, settings: Settings
) -> tuple[AccessTokenClaims, AuthorizedActor] | None:
    token = request.headers.get("x-development-session")
    if token is None:
        return None
    try:
        authenticated = await AccountAuthenticationService(session, settings).authenticate_session(token)
        actor = await AuthorizationService(SecurityRepository(session)).resolve_human_actor(
            user_id=authenticated.user_id,
            tenant_id=authenticated.tenant_id,
            correlation_id="session-projection",
        )
    except (AccountAuthenticationError, PermissionError):
        return None
    return (
        AccessTokenClaims(
            user_id=authenticated.user_id,
            tenant_id=authenticated.tenant_id,
            expires_at=authenticated.expires_at,
        ),
        actor,
    )


# 1. 输入：HTTP 调用方传入的 request、credentials、session、settings，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 SessionProjection；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/session", response_model=SessionProjection)
async def get_session_projection(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> SessionProjection:
    if settings.environment.lower() != "development":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="local_session_bridge_not_configured",
        )
    session_result = await _session_actor(request, session, settings)
    if session_result is not None:
        claims, actor = session_result
    else:
        claims = _claims_or_unauthorized(credentials, settings)
        try:
            actor = await AuthorizationService(SecurityRepository(session)).resolve_human_actor(
                user_id=claims.user_id,
                tenant_id=claims.tenant_id,
                correlation_id="session-projection",
            )
        except PermissionError:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None
    if actor.user_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied")
    return SessionProjection(
        user_id=actor.user_id,
        tenant_id=actor.tenant_id,
        display_name=actor.display_name,
        roles=tuple(sorted(actor.roles, key=lambda role: role.value)),
        capabilities=_capabilities(actor),
        environment="local_development",
        expires_at=claims.expires_at,
    )
