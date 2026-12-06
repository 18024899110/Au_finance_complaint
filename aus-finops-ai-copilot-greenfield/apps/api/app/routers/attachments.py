# ruff: noqa: B008
"""Tenant- and Case-scoped attachment APIs with opaque storage boundaries."""
from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.config import Settings, get_settings
from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.integrations.safe_document_reader import (
    SafeDocumentReader,
    SafeDocumentReaderUnavailable,
    UnavailableSafeDocumentReader,
)
from apps.api.app.models.attachment import CaseAttachment
from apps.api.app.repositories.attachment_repository import AttachmentRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.attachments import (
    AttachmentListResponse,
    AttachmentProjection,
    AttachmentReprocessResponse,
    AttachmentUploadResponse,
)
from apps.api.app.security.authorization import AuthorizationService, ResourceNotFound, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.attachment_admission_service import (
    AttachmentAdmissionService,
    AttachmentLimitExceeded,
    AttachmentUploadInProgress,
    AttachmentUploadRequest,
)
from apps.api.app.services.attachment_content_service import (
    AttachmentContentService,
    AttachmentContentUnavailable,
)
from apps.api.app.services.attachment_object_service import AttachmentObjectService
from apps.api.app.services.attachment_reprocessing_service import (
    AttachmentReprocessingConflict,
    AttachmentReprocessingService,
)
from apps.api.app.storage.s3_quarantine_object_store import S3QuarantineObjectStore

router = APIRouter(tags=["attachments"])


# 1. 输入：HTTP 调用方传入的 无显式参数，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 SafeDocumentReader；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def get_safe_document_reader() -> SafeDocumentReader:
    return UnavailableSafeDocumentReader()


# 1. 输入：HTTP 调用方传入的 session、settings，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AttachmentAdmissionService；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def get_attachment_admission_service(
    session: AsyncSession = Depends(get_session), settings: Settings = Depends(get_settings)
) -> AttachmentAdmissionService:
    try:
        store = S3QuarantineObjectStore.from_settings(settings)
    except RuntimeError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="attachment_storage_not_configured",
        ) from None
    return AttachmentAdmissionService(
        session=session,
        authorization=AuthorizationService(SecurityRepository(session)),
        object_service=AttachmentObjectService(store),
        object_store=store,
    )


# 1. 输入：HTTP 调用方传入的 session、actor、case_id、permission，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 None；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _require_case_permission(
    *, session: AsyncSession, actor: AuthorizedActor, case_id: UUID, permission: Permission
) -> None:
    try:
        await AuthorizationService(SecurityRepository(session)).require(
            actor, permission, ResourceRef(ResourceType.CASE, case_id)
        )
    except ResourceNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None


# 1. 输入：HTTP 调用方传入的 attachment，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AttachmentProjection；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def _projection(attachment: CaseAttachment) -> AttachmentProjection:
    return AttachmentProjection(
        attachment_id=attachment.attachment_id,
        source_id=attachment.source_id,
        current_source_version_id=attachment.current_source_version_id,
        pending_source_version_id=attachment.pending_source_version_id,
        processing_status=attachment.processing_status,
        lifecycle_status=attachment.lifecycle_status,
        authoritative_bytes=attachment.authoritative_bytes,
        authoritative_page_count=attachment.authoritative_page_count,
        extraction_quality=attachment.extraction_quality,
        failure_code=attachment.failure_code,
        warning_codes=tuple(attachment.warning_codes),
        version=attachment.version,
    )


# 1. 输入：HTTP 调用方传入的 session、tenant_id、case_id、attachment_id，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 CaseAttachment；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _load_attachment(
    *, session: AsyncSession, tenant_id: UUID, case_id: UUID, attachment_id: UUID
) -> CaseAttachment:
    attachment = await session.scalar(
        select(CaseAttachment).where(
            CaseAttachment.tenant_id == tenant_id,
            CaseAttachment.case_id == case_id,
            CaseAttachment.attachment_id == attachment_id,
        )
    )
    if attachment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    return attachment


# 1. 输入：HTTP 调用方传入的 case_id、request、idempotency_key、content_length、actor、session、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AttachmentUploadResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/cases/{case_id}/attachments",
    response_model=AttachmentUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_attachment(
    case_id: UUID,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key"),
    content_length: int = Header(alias="Content-Length"),
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
    service: AttachmentAdmissionService = Depends(get_attachment_admission_service),
) -> AttachmentUploadResponse:
    await _require_case_permission(
        session=session, actor=actor, case_id=case_id, permission=Permission.ATTACHMENT_UPLOAD
    )
    await session.rollback()
    try:
        result = await service.begin_upload(
            actor=actor,
            request=AttachmentUploadRequest(
                case_id=case_id,
                client_request_id=idempotency_key,
                declared_bytes=content_length,
                submitted_mime_type=request.headers.get("content-type"),
                content=_stream_request(request),
            ),
        )
    except (AttachmentLimitExceeded, AttachmentUploadInProgress, ValueError) as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    return AttachmentUploadResponse(
        attachment_id=result.attachment_id,
        source_id=result.source_id,
        source_version_id=result.source_version_id,
        processing_job_id=result.processing_job_id,
        was_duplicate=result.was_duplicate,
    )


# 1. 输入：HTTP 调用方传入的 request，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AsyncIterator[bytes]；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _stream_request(request: Request) -> AsyncIterator[bytes]:
    async for chunk in request.stream():
        if chunk:
            yield chunk


# 1. 输入：HTTP 调用方传入的 case_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AttachmentListResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/cases/{case_id}/attachments", response_model=AttachmentListResponse)
async def list_attachments(
    case_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> AttachmentListResponse:
    await _require_case_permission(
        session=session, actor=actor, case_id=case_id, permission=Permission.ATTACHMENT_READ
    )
    attachments = await AttachmentRepository(session).list_active(
        tenant_id=actor.tenant_id, case_id=case_id
    )
    return AttachmentListResponse(attachments=tuple(_projection(attachment) for attachment in attachments))


# 1. 输入：HTTP 调用方传入的 case_id、attachment_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AttachmentProjection；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get(
    "/api/v1/cases/{case_id}/attachments/{attachment_id}/status",
    response_model=AttachmentProjection,
)
async def get_attachment_status(
    case_id: UUID,
    attachment_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> AttachmentProjection:
    await _require_case_permission(
        session=session, actor=actor, case_id=case_id, permission=Permission.ATTACHMENT_READ
    )
    return _projection(
        await _load_attachment(
            session=session, tenant_id=actor.tenant_id, case_id=case_id, attachment_id=attachment_id
        )
    )


# 1. 输入：HTTP 调用方传入的 case_id、attachment_id、actor、session、reader，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 Response；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/cases/{case_id}/attachments/{attachment_id}/content")
async def get_attachment_content(
    case_id: UUID,
    attachment_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
    reader: SafeDocumentReader = Depends(get_safe_document_reader),
) -> Response:
    await _require_case_permission(
        session=session, actor=actor, case_id=case_id, permission=Permission.ATTACHMENT_READ
    )
    try:
        content = await AttachmentContentService(session=session, reader=reader).read(
            tenant_id=actor.tenant_id, case_id=case_id, attachment_id=attachment_id
        )
    except AttachmentContentUnavailable as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    except SafeDocumentReaderUnavailable as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=error.code) from None
    return Response(content=content.body, media_type=content.media_type)


# 1. 输入：HTTP 调用方传入的 case_id、attachment_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AttachmentReprocessResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/cases/{case_id}/attachments/{attachment_id}/reprocess",
    response_model=AttachmentReprocessResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reprocess_attachment(
    case_id: UUID,
    attachment_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> AttachmentReprocessResponse:
    await _require_case_permission(
        session=session, actor=actor, case_id=case_id, permission=Permission.ATTACHMENT_REPROCESS
    )
    await session.rollback()
    try:
        result = await AttachmentReprocessingService(session).reprocess(
            tenant_id=actor.tenant_id, case_id=case_id, attachment_id=attachment_id
        )
    except AttachmentReprocessingConflict as error:
        if str(error) == "attachment_not_found":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    return AttachmentReprocessResponse(
        source_version_id=result.source_version_id,
        processing_job_id=result.processing_job_id,
    )


# 1. 输入：HTTP 调用方传入的 case_id、attachment_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 None；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/cases/{case_id}/attachments/{attachment_id}/quarantine-release-requests",
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
)
async def request_quarantine_release(
    case_id: UUID,
    attachment_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_case_permission(
        session=session,
        actor=actor,
        case_id=case_id,
        permission=Permission.ATTACHMENT_QUARANTINE_REQUEST_RELEASE,
    )
    await _load_attachment(
        session=session, tenant_id=actor.tenant_id, case_id=case_id, attachment_id=attachment_id
    )
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="safe_preview_not_configured")
