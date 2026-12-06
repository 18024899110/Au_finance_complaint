# ruff: noqa: B008
"""Scoped export job and artifact download routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.schemas.exports import DownloadGrantResponse, ExportJobView
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.export_query_service import ExportJobUnavailable, ExportQueryService

router = APIRouter(tags=["exports"])


# 1. 输入：HTTP 调用方传入的 export_job_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ExportJobView；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/exports/{export_job_id}", response_model=ExportJobView)
async def get_export_job(
    export_job_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> ExportJobView:
    try:
        return await ExportQueryService(session).get(actor=actor, export_job_id=export_job_id)
    except (AuthorizationDenied, ExportJobUnavailable):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None


# 1. 输入：HTTP 调用方传入的 artifact_id、actor，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 DownloadGrantResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/export-artifacts/{artifact_id}/download-grant",
    response_model=DownloadGrantResponse,
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
)
async def create_download_grant(
    artifact_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
) -> DownloadGrantResponse:
    del artifact_id, actor
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="export_download_provider_not_configured",
    )


# 1. 输入：HTTP 调用方传入的 opaque_grant、actor，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 Response；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/export-downloads/{opaque_grant}")
async def download_export(
    opaque_grant: str,
    actor: AuthorizedActor = Depends(get_current_actor),
) -> Response:
    del opaque_grant, actor
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="export_download_provider_not_configured",
    )
