# ruff: noqa: B008
"""Scoped Draft review task API; no Finding or reason text is projected here."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.schemas.draft_reviews import (
    ClaimReviewTaskRequest,
    ResolvedReviewTaskResponse,
    ResolveReviewTaskRequest,
    ReviewTaskListResponse,
    ReviewTaskView,
)
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.draft_review_query_service import (
    DraftReviewQueryService,
    DraftReviewTaskUnavailable,
)
from apps.api.app.services.draft_review_service import (
    DraftReviewConflictError,
    DraftReviewService,
    ReviewReasonProtectionUnavailable,
)
from packages.schemas.compliance import DraftReviewResolutionRequest

router = APIRouter(tags=["review-tasks"])


# 1. 输入：HTTP 调用方传入的 actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ReviewTaskListResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/review-tasks", response_model=ReviewTaskListResponse)
async def list_review_tasks(
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> ReviewTaskListResponse:
    return ReviewTaskListResponse(tasks=await DraftReviewQueryService(session).list(actor=actor))


# 1. 输入：HTTP 调用方传入的 task_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ReviewTaskView；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/review-tasks/{task_id}", response_model=ReviewTaskView)
async def get_review_task(
    task_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> ReviewTaskView:
    try:
        return await DraftReviewQueryService(session).get(actor=actor, task_id=task_id)
    except (AuthorizationDenied, DraftReviewTaskUnavailable):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None


# 1. 输入：HTTP 调用方传入的 task_id、request、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ReviewTaskView；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/api/v1/review-tasks/{task_id}/claim", response_model=ReviewTaskView)
async def claim_review_task(
    task_id: UUID,
    request: ClaimReviewTaskRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> ReviewTaskView:
    try:
        await DraftReviewService(session).claim(
            actor=actor, task_id=task_id, expected_task_version=request.expected_task_version
        )
        return await DraftReviewQueryService(session).get(actor=actor, task_id=task_id)
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="review_not_authorized") from None
    except (DraftReviewConflictError, DraftReviewTaskUnavailable):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="review_task_conflict") from None


# 1. 输入：HTTP 调用方传入的 task_id、request、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ResolvedReviewTaskResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/api/v1/review-tasks/{task_id}/resolve", response_model=ResolvedReviewTaskResponse)
async def resolve_review_task(
    task_id: UUID,
    request: ResolveReviewTaskRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> ResolvedReviewTaskResponse:
    try:
        resolved_task_id = await DraftReviewService(session).resolve(
            actor=actor,
            task_id=task_id,
            resolution=DraftReviewResolutionRequest(
                resolution=request.resolution,
                reason=request.reason,
                support_artifact_id=request.support_artifact_id,
                expected_task_version=request.expected_task_version,
            ),
            client_request_id=request.client_request_id,
        )
    except ReviewReasonProtectionUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="review_reason_protection_not_configured",
        ) from None
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="review_not_authorized") from None
    except DraftReviewConflictError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="review_task_conflict") from None
    return ResolvedReviewTaskResponse(task_id=resolved_task_id)
