# ruff: noqa: B008
"""Authorised Run projections and durable SSE event delivery."""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.models.conversation import AgentRun
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.conversation_runtime import RunResponse, RuntimeUnavailableResponse
from apps.api.app.security.authorization import AuthorizationService, ResourceNotFound, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.sse_service import SseService

router = APIRouter(tags=["runs"])


# 1. 输入：HTTP 调用方传入的 session、actor、run_id、permission，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AgentRun；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _load_authorized_run(
    *, session: AsyncSession, actor: AuthorizedActor, run_id: UUID, permission: Permission
) -> AgentRun:
    run = await RunEventRepository(session).get_run_for_tenant(
        tenant_id=actor.tenant_id, run_id=run_id
    )
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    try:
        await AuthorizationService(SecurityRepository(session)).require(
            actor, permission, ResourceRef(ResourceType.CASE, run.case_id)
        )
    except ResourceNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None
    return run


# 1. 输入：HTTP 调用方传入的 无显式参数，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 RuntimeUnavailableResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def _runtime_not_enabled() -> RuntimeUnavailableResponse:
    return RuntimeUnavailableResponse()


# 1. 输入：HTTP 调用方传入的 run_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 RunResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/runs/{run_id}", response_model=RunResponse)
async def get_run(
    run_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> RunResponse:
    run = await _load_authorized_run(
        session=session, actor=actor, run_id=run_id, permission=Permission.CASE_READ
    )
    return RunResponse(
        run_id=run.run_id,
        conversation_id=run.conversation_id,
        turn_id=run.turn_id,
        status=run.status,
        attempt_no=run.attempt_no,
        version=run.version,
    )


# 1. 输入：HTTP 调用方传入的 run_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 RuntimeUnavailableResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/runs/{run_id}/cancel",
    response_model=RuntimeUnavailableResponse,
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
)
async def cancel_run(
    run_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> RuntimeUnavailableResponse:
    await _load_authorized_run(
        session=session, actor=actor, run_id=run_id, permission=Permission.CASE_RUN
    )
    return _runtime_not_enabled()


# 1. 输入：HTTP 调用方传入的 run_id、idempotency_key、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 RuntimeUnavailableResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/runs/{run_id}/retry",
    response_model=RuntimeUnavailableResponse,
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
)
async def retry_run(
    run_id: UUID,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> RuntimeUnavailableResponse:
    del idempotency_key
    await _load_authorized_run(
        session=session, actor=actor, run_id=run_id, permission=Permission.CASE_RUN
    )
    return _runtime_not_enabled()


# 1. 输入：HTTP 调用方传入的 query_after、last_event_id，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 int；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def _resolve_cursor(*, query_after: int | None, last_event_id: str | None) -> int:
    if last_event_id is None:
        return query_after if query_after is not None else 0
    try:
        header_after = int(last_event_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="invalid_event_cursor"
        ) from None
    if header_after < 0 or (query_after is not None and query_after != header_after):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid_event_cursor")
    return header_after


# 1. 输入：HTTP 调用方传入的 run_id、after、last_event_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 StreamingResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/runs/{run_id}/events")
async def stream_run_events(
    run_id: UUID,
    after: int | None = Query(default=None, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    cursor = _resolve_cursor(query_after=after, last_event_id=last_event_id)
    await _load_authorized_run(
        session=session, actor=actor, run_id=run_id, permission=Permission.CASE_READ
    )
    events = SseService(
        RunEventRepository(session),
        AuthorizationService(SecurityRepository(session)),
        page_size=100,
    )

    # 1. 输入：HTTP 调用方传入的 无显式参数，以及认证和租户上下文。
    # 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
    # 3. 输出：返回签名约定的 AsyncIterator[bytes]；业务异常转换为约定的 HTTP 错误响应。
    # 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
    async def body() -> AsyncIterator[bytes]:
        async for event in events.stream(actor=actor, run_id=run_id, after=cursor):
            yield event.encode()

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
