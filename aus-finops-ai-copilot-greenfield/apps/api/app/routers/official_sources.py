# ruff: noqa: B008
"""System Administrator metadata-only official source allowlist endpoints."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.schemas.official_sources import (
    OfficialSourceDecisionRequest,
    OfficialSourceMetadata,
    OfficialSourceProposal,
    OfficialSourceReenableRequest,
    OfficialSourceSuspensionRequest,
)
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.official_source_admin_service import (
    OfficialSourceAdminService,
    OfficialSourceConflict,
    OfficialSourceValidationError,
)

router = APIRouter(prefix="/admin/official-sources", tags=["official-sources"])


# 1. 输入：HTTP 调用方传入的 session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 OfficialSourceAdminService；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def get_official_source_admin_service(
    session: AsyncSession = Depends(get_session),
) -> OfficialSourceAdminService:
    return OfficialSourceAdminService(session)


# 1. 输入：HTTP 调用方传入的 request、actor、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 OfficialSourceMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("", response_model=OfficialSourceMetadata, status_code=status.HTTP_201_CREATED)
async def propose_source(
    request: OfficialSourceProposal,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: OfficialSourceAdminService = Depends(get_official_source_admin_service),
) -> OfficialSourceMetadata:
    return await _command(lambda: service.propose(actor=actor, request=request))


# 1. 输入：HTTP 调用方传入的 source_id、request、expected_version、actor、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 OfficialSourceMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.put("/{source_id}", response_model=OfficialSourceMetadata)
async def propose_source_change(
    source_id: UUID,
    request: OfficialSourceProposal,
    expected_version: int = Query(ge=1),
    actor: AuthorizedActor = Depends(get_current_actor),
    service: OfficialSourceAdminService = Depends(get_official_source_admin_service),
) -> OfficialSourceMetadata:
    return await _command(
        lambda: service.propose(
            actor=actor,
            source_id=source_id,
            expected_version=expected_version,
            request=request,
        )
    )


# 1. 输入：HTTP 调用方传入的 actor、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 tuple[OfficialSourceMetadata, ...]；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("", response_model=tuple[OfficialSourceMetadata, ...])
async def list_sources(
    actor: AuthorizedActor = Depends(get_current_actor),
    service: OfficialSourceAdminService = Depends(get_official_source_admin_service),
) -> tuple[OfficialSourceMetadata, ...]:
    return await _command(lambda: service.list(actor=actor))


# 1. 输入：HTTP 调用方传入的 source_id、actor、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 OfficialSourceMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/{source_id}", response_model=OfficialSourceMetadata)
async def get_source(
    source_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: OfficialSourceAdminService = Depends(get_official_source_admin_service),
) -> OfficialSourceMetadata:
    return await _command(lambda: service.get(actor=actor, source_id=source_id))


# 1. 输入：HTTP 调用方传入的 source_id、request、actor、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 OfficialSourceMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/{source_id}/approve", response_model=OfficialSourceMetadata)
async def decide_source(
    source_id: UUID,
    request: OfficialSourceDecisionRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: OfficialSourceAdminService = Depends(get_official_source_admin_service),
) -> OfficialSourceMetadata:
    return await _command(
        lambda: service.decide(
            actor=actor,
            source_id=source_id,
            decision=request.decision,
            expected_version=request.expected_version,
            reason=request.reason,
        )
    )


# 1. 输入：HTTP 调用方传入的 source_id、request、actor、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 OfficialSourceMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/{source_id}/suspend", response_model=OfficialSourceMetadata)
async def suspend_source(
    source_id: UUID,
    request: OfficialSourceSuspensionRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: OfficialSourceAdminService = Depends(get_official_source_admin_service),
) -> OfficialSourceMetadata:
    return await _command(
        lambda: service.suspend(
            actor=actor,
            source_id=source_id,
            expected_version=request.expected_version,
            reason=request.reason,
        )
    )


# 1. 输入：HTTP 调用方传入的 source_id、request、actor、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 OfficialSourceMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/{source_id}/reenable", response_model=OfficialSourceMetadata)
async def reenable_source(
    source_id: UUID,
    request: OfficialSourceReenableRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: OfficialSourceAdminService = Depends(get_official_source_admin_service),
) -> OfficialSourceMetadata:
    return await _command(
        lambda: service.request_reenable(
            actor=actor,
            source_id=source_id,
            request_id=request.client_request_id,
            expected_version=request.expected_version,
        )
    )


# 1. 输入：HTTP 调用方传入的 callback，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 Result；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _command[Result](callback: Callable[[], Awaitable[Result]]) -> Result:
    try:
        return await callback()
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None
    except OfficialSourceValidationError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from None
    except OfficialSourceConflict as error:
        response_status = (
            status.HTTP_404_NOT_FOUND
            if str(error) == "official_source_not_found"
            else status.HTTP_409_CONFLICT
        )
        raise HTTPException(status_code=response_status, detail=str(error)) from None
