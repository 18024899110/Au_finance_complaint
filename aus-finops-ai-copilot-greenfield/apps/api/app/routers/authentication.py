# ruff: noqa: B008
"""Development-only local account authentication endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.config import Settings, get_settings
from apps.api.app.db.session import get_session
from apps.api.app.schemas.authentication import (
    LoginRequest,
    RegisterRequest,
    RegistrationResponse,
    SessionTokenResponse,
)
from apps.api.app.services.account_authentication_service import (
    AccountAuthenticationError,
    AccountAuthenticationService,
    InvitationError,
)

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


# 1. 输入：HTTP 调用方传入的 session、settings，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AccountAuthenticationService；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def get_authentication_service(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AccountAuthenticationService:
    return AccountAuthenticationService(session, settings)


# 1. 输入：HTTP 调用方传入的 request、session、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 SessionTokenResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/login", response_model=SessionTokenResponse)
async def login(
    request: LoginRequest,
    session: AsyncSession = Depends(get_session),
    service: AccountAuthenticationService = Depends(get_authentication_service),
) -> SessionTokenResponse:
    try:
        result = await service.login(
            email=request.email,
            password=request.password,
            tenant_id=request.tenant_id,
        )
    except (AccountAuthenticationError, InvitationError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_credentials"
        ) from None
    authenticated_session = await service.authenticate_session(result.value)
    # The browser immediately calls SessionProjection after receiving this response. Commit the
    # opaque session before returning so that the follow-up request cannot observe an uncommitted
    # AuthSession row from the dependency transaction.
    await session.commit()
    return SessionTokenResponse(
        session_token=result.value,
        expires_at=result.expires_at,
        user_id=authenticated_session.user_id,
        tenant_id=authenticated_session.tenant_id,
    )


# 1. 输入：HTTP 调用方传入的 request、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 RegistrationResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/register", response_model=RegistrationResponse, status_code=status.HTTP_201_CREATED)
async def register(
    request: RegisterRequest,
    service: AccountAuthenticationService = Depends(get_authentication_service),
) -> RegistrationResponse:
    try:
        user = await service.register(
            email=request.email,
            password=request.password,
            display_name=request.display_name,
            invitation_code=request.invitation_code,
        )
    except InvitationError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="registration_unavailable"
        ) from None
    except (AccountAuthenticationError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="registration_unavailable"
        ) from None
    return RegistrationResponse(user_id=user.user_id, display_name=user.display_name)


# 1. 输入：HTTP 调用方传入的 request、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 None；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    service: AccountAuthenticationService = Depends(get_authentication_service),
) -> None:
    token = request.headers.get("x-development-session")
    if token:
        try:
            await service.revoke(token)
        except AccountAuthenticationError:
            pass
