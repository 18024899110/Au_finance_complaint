# ruff: noqa: B008
"""Scoped Draft reads and commands delegated to Plan 06 domain services."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.schemas.drafts import (
    DraftApprovalDecisionRequest,
    DraftListResponse,
    DraftSubmissionRequest,
    ManualDraftEditRequest,
)
from apps.api.app.schemas.exports import CreateExportRequest, ExportJobResponse
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.draft_content_capability_service import DraftContentCapabilityService
from apps.api.app.services.draft_diff_service import (
    DraftDiff,
    DraftDiffScopeError,
    DraftDiffService,
)
from apps.api.app.services.draft_service import DraftScopeError, DraftService
from apps.api.app.services.export_service import ExportService
from packages.schemas.drafts import (
    ApprovedCopyPayload,
    DraftApprovalDecisionRef,
    DraftApprovalSubmissionRef,
    DraftView,
)

router = APIRouter(tags=["drafts"])


# 1. 输入：HTTP 调用方传入的 error，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 HTTPException；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def _unavailable(error: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail="draft_operation_unavailable")


# 1. 输入：HTTP 调用方传入的 case_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 DraftListResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/cases/{case_id}/drafts", response_model=DraftListResponse)
async def list_drafts(
    case_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> DraftListResponse:
    try:
        views = await DraftService(session).list_case_versions(actor=actor, case_id=case_id)
    except (AuthorizationDenied, DraftScopeError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None
    capabilities = DraftContentCapabilityService(session)
    projected: list[DraftView] = []
    for view in views:
        projected.append(
            view.model_copy(
                update={
                    "capabilities": await capabilities.capabilities(
                        actor=actor, draft_version_id=view.version.draft_version_id
                    )
                }
            )
        )
    return DraftListResponse(drafts=tuple(projected))


# 1. 输入：HTTP 调用方传入的 draft_version_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 DraftView；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/drafts/{draft_version_id}", response_model=DraftView)
async def get_draft(
    draft_version_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> DraftView:
    try:
        view = await DraftService(session).get_version(actor=actor, draft_version_id=draft_version_id)
        capabilities = await DraftContentCapabilityService(session).capabilities(
            actor=actor, draft_version_id=draft_version_id
        )
    except (AuthorizationDenied, DraftScopeError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None
    return view.model_copy(update={"capabilities": capabilities})


# 1. 输入：HTTP 调用方传入的 draft_version_id、base、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 DraftDiff；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/drafts/{draft_version_id}/diff", response_model=DraftDiff)
async def get_draft_diff(
    draft_version_id: UUID,
    base: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> DraftDiff:
    try:
        return await DraftDiffService(session).compare(
            actor=actor,
            base_draft_version_id=base,
            target_draft_version_id=draft_version_id,
        )
    except (AuthorizationDenied, DraftDiffScopeError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None


# 1. 输入：HTTP 调用方传入的 draft_version_id、request、actor，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 None；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/drafts/{draft_version_id}/manual-edits",
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
)
async def manual_edit_draft(
    draft_version_id: UUID,
    request: ManualDraftEditRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
) -> None:
    del draft_version_id, request, actor
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="manual_draft_edit_configuration_not_available",
    )


# 1. 输入：HTTP 调用方传入的 draft_version_id、request、actor，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 DraftApprovalSubmissionRef；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/drafts/{draft_version_id}/submit",
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
)
async def submit_draft(
    draft_version_id: UUID,
    request: DraftSubmissionRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
) -> DraftApprovalSubmissionRef:
    del draft_version_id, request, actor
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="approval_reason_protection_not_configured",
    )


# 1. 输入：HTTP 调用方传入的 submission_id、request、actor，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 DraftApprovalDecisionRef；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/draft-submissions/{submission_id}/decision",
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
)
async def decide_draft_submission(
    submission_id: UUID,
    request: DraftApprovalDecisionRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
) -> DraftApprovalDecisionRef:
    del submission_id, request, actor
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="approval_reason_protection_not_configured",
    )


# 1. 输入：HTTP 调用方传入的 draft_version_id、expected_content_hash、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ApprovedCopyPayload；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/api/v1/drafts/{draft_version_id}/copy", response_model=ApprovedCopyPayload)
async def copy_draft(
    draft_version_id: UUID,
    expected_content_hash: str,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> ApprovedCopyPayload:
    try:
        return await DraftContentCapabilityService(session).copy_payload(
            actor=actor,
            draft_version_id=draft_version_id,
            expected_content_hash=expected_content_hash,
        )
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="copy_not_authorized") from None


# 1. 输入：HTTP 调用方传入的 draft_version_id、request、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ExportJobResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/api/v1/drafts/{draft_version_id}/exports", response_model=ExportJobResponse)
async def request_export(
    draft_version_id: UUID,
    request: CreateExportRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> ExportJobResponse:
    try:
        export = await ExportService(session).request(
            actor=actor,
            draft_version_id=draft_version_id,
            format=request.format,
            client_request_id=request.client_request_id,
        )
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="export_not_authorized") from None
    except RuntimeError as error:
        raise _unavailable(error) from None
    return ExportJobResponse(export=export)
