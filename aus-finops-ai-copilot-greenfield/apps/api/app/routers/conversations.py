# ruff: noqa: B008
"""Authorised Case Conversation routes.

Writes intentionally fail closed until the deployment has a real message protector plus the
approved attachment and graph preconditions.  This router never constructs a protector itself.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.repositories.conversation_repository import ConversationRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.conversation_runtime import (
    AttachmentRunBlockerResponse,
    AttachmentRunGateResponse,
    ConversationResponse,
    CreateTurnRequest,
    LegacyCaseReadOnlyResponse,
    RuntimeUnavailableResponse,
    StartConversationRequest,
)
from apps.api.app.security.authorization import AuthorizationService, ResourceNotFound, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.case_run_precondition_service import CaseRunPreconditionService

router = APIRouter(tags=["conversations"])


# 1. 输入：HTTP 调用方传入的 session、actor、case_id、permission，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 None；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _require_case_permission(
    *,
    session: AsyncSession,
    actor: AuthorizedActor,
    case_id: UUID,
    permission: Permission,
) -> None:
    try:
        await AuthorizationService(SecurityRepository(session)).require(
            actor, permission, ResourceRef(ResourceType.CASE, case_id)
        )
    except ResourceNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None


# 1. 输入：HTTP 调用方传入的 无显式参数，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 RuntimeUnavailableResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def _runtime_not_enabled() -> RuntimeUnavailableResponse:
    return RuntimeUnavailableResponse()


# 1. 输入：HTTP 调用方传入的 session、tenant_id、case_id，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 JSONResponse | None；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _attachment_gate_response(
    *, session: AsyncSession, tenant_id: UUID, case_id: UUID
) -> JSONResponse | None:
    result = await CaseRunPreconditionService(session).evaluate(tenant_id=tenant_id, case_id=case_id)
    if result.is_satisfied:
        return None
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=AttachmentRunGateResponse(
            blockers=tuple(
                AttachmentRunBlockerResponse(
                    code=blocker.code.value,
                    attachment_id=blocker.attachment_id,
                    processing_status=blocker.processing_status,
                )
                for blocker in result.blockers
            )
        ).model_dump(mode="json"),
    )


# 1. 输入：HTTP 调用方传入的 case_id、_、idempotency_key、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 RuntimeUnavailableResponse | JSONResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/cases/{case_id}/conversation/start",
    response_model=RuntimeUnavailableResponse,
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    responses={status.HTTP_409_CONFLICT: {"model": LegacyCaseReadOnlyResponse}},
)
async def start_conversation(
    case_id: UUID,
    _: StartConversationRequest,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> RuntimeUnavailableResponse | JSONResponse:
    """Authorize an initial command but never persist it before runtime enablement."""
    del idempotency_key
    repository = ConversationRepository(session)
    case = await repository.get_case_for_tenant(case_id=case_id, tenant_id=actor.tenant_id)
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    await _require_case_permission(
        session=session, actor=actor, case_id=case_id, permission=Permission.CASE_RUN
    )
    if case.technical_state != "active":
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=LegacyCaseReadOnlyResponse().model_dump(),
        )
    if gate_response := await _attachment_gate_response(
        session=session, tenant_id=actor.tenant_id, case_id=case_id
    ):
        return gate_response
    return _runtime_not_enabled()


# 1. 输入：HTTP 调用方传入的 case_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ConversationResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get(
    "/api/v1/cases/{case_id}/conversation",
    response_model=ConversationResponse,
)
async def get_case_conversation(
    case_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> ConversationResponse:
    await _require_case_permission(
        session=session, actor=actor, case_id=case_id, permission=Permission.CASE_READ
    )
    conversation = await ConversationRepository(session).get_conversation_for_case_tenant(
        case_id=case_id, tenant_id=actor.tenant_id
    )
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    active_run = (
        await ConversationRepository(session).get_run_for_turn(
            turn_id=conversation.active_turn_id, tenant_id=actor.tenant_id
        )
        if conversation.active_turn_id is not None
        else None
    )
    return ConversationResponse(
        conversation_id=conversation.conversation_id,
        case_id=conversation.case_id,
        status=conversation.status,
        active_turn_id=conversation.active_turn_id,
        active_run_id=active_run.run_id if active_run is not None else None,
        active_run_status=active_run.status if active_run is not None else None,
        summary_cursor=conversation.summary_cursor,
        version=conversation.version,
    )


# 1. 输入：HTTP 调用方传入的 conversation_id、_、idempotency_key、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 RuntimeUnavailableResponse | JSONResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/conversations/{conversation_id}/turns",
    response_model=RuntimeUnavailableResponse,
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
)
async def create_turn(
    conversation_id: UUID,
    _: CreateTurnRequest,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> RuntimeUnavailableResponse | JSONResponse:
    """Reject safely until all turn-acceptance prerequisites are active."""
    del idempotency_key
    conversation = await ConversationRepository(session).get_conversation_for_tenant(
        conversation_id=conversation_id, tenant_id=actor.tenant_id
    )
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    await _require_case_permission(
        session=session,
        actor=actor,
        case_id=conversation.case_id,
        permission=Permission.CASE_RUN,
    )
    if gate_response := await _attachment_gate_response(
        session=session, tenant_id=actor.tenant_id, case_id=conversation.case_id
    ):
        return gate_response
    return _runtime_not_enabled()
