# ruff: noqa: B008
"""Tenant-policy intake with explicit configuration and opaque object storage."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.config import Settings, get_settings
from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.models.policy import TenantPolicy
from apps.api.app.models.security import ActiveConfiguration, ConfigurationVersion
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.policies import (
    PolicyReviewRequest,
    TenantPolicyMetadata,
    TenantPolicyMetadataList,
    TenantPolicyUploadRequest,
    TenantPolicyUploadResponse,
)
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.attachment_object_service import AttachmentObjectService
from apps.api.app.services.policy_review_service import PolicyReviewConflict, PolicyReviewService
from apps.api.app.services.tenant_policy_service import (
    PolicyUploadConflict,
    PolicyUploadLimits,
    TenantPolicyService,
)
from apps.api.app.storage.s3_quarantine_object_store import S3QuarantineObjectStore
from packages.schemas.policy_types import PolicyApplicability

router = APIRouter(tags=["policies"])

POLICY_INGESTION_LIMITS_KEY = "policy_ingestion_limits"


# 1. 输入：HTTP 调用方传入的 actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 TenantPolicyMetadataList；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/policies", response_model=TenantPolicyMetadataList)
async def list_tenant_policy_metadata(
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> TenantPolicyMetadataList:
    try:
        await AuthorizationService(SecurityRepository(session)).require(actor, Permission.POLICY_READ)
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None
    policies = (
        await session.scalars(
            select(TenantPolicy)
            .where(TenantPolicy.tenant_id == actor.tenant_id)
            .order_by(TenantPolicy.updated_at.desc(), TenantPolicy.policy_id)
        )
    ).all()
    return TenantPolicyMetadataList(
        policies=tuple(
            TenantPolicyMetadata(
                policy_id=policy.policy_id,
                title=policy.title,
                product_area=policy.product_area,
                jurisdiction=policy.jurisdiction,
                lifecycle_status=policy.lifecycle_status,
                current_policy_version_id=policy.current_policy_version_id,
                pending_policy_version_id=policy.pending_policy_version_id,
                version=policy.version,
            )
            for policy in policies
        )
    )


# 1. 输入：HTTP 调用方传入的 actor、session、settings，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 TenantPolicyService；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def get_tenant_policy_service(
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> TenantPolicyService:
    limits = await _active_policy_upload_limits(session=session, tenant_id=actor.tenant_id)
    try:
        store = S3QuarantineObjectStore.from_settings(settings)
    except RuntimeError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="policy_storage_not_configured",
        ) from None
    return TenantPolicyService(
        session=session,
        object_service=AttachmentObjectService(store),
        object_store=store,
        limits=limits,
    )


# 1. 输入：HTTP 调用方传入的 session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 PolicyReviewService；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def get_policy_review_service(
    session: AsyncSession = Depends(get_session),
) -> PolicyReviewService:
    return PolicyReviewService(session)


# 1. 输入：HTTP 调用方传入的 session、tenant_id，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 PolicyUploadLimits；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _active_policy_upload_limits(*, session: AsyncSession, tenant_id: UUID) -> PolicyUploadLimits:
    payload: dict[str, object] | None = await session.scalar(
        select(ConfigurationVersion.payload)
        .join(
            ActiveConfiguration,
            ActiveConfiguration.configuration_version_id
            == ConfigurationVersion.configuration_version_id,
        )
        .where(
            ActiveConfiguration.tenant_id == tenant_id,
            ActiveConfiguration.key == POLICY_INGESTION_LIMITS_KEY,
        )
    )
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="policy_ingestion_limits_not_configured",
        )
    value = payload.get("max_file_bytes")
    if not isinstance(value, int):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="policy_ingestion_limits_invalid",
        )
    try:
        return PolicyUploadLimits(max_file_bytes=value)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="policy_ingestion_limits_invalid",
        ) from None


# 1. 输入：HTTP 调用方传入的 request、idempotency_key、policy_title、product_area、jurisdiction、effective_from、effective_to、original_filename、content_length、actor、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 TenantPolicyUploadResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/policies",
    response_model=TenantPolicyUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_tenant_policy(
    request: Request,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    policy_title: str = Header(alias="X-Policy-Title"),
    product_area: str = Header(alias="X-Policy-Product-Area"),
    jurisdiction: str = Header(alias="X-Policy-Jurisdiction"),
    effective_from: date = Header(alias="X-Policy-Effective-From"),
    effective_to: date | None = Header(default=None, alias="X-Policy-Effective-To"),
    original_filename: str = Header(alias="X-Original-Filename"),
    content_length: int = Header(alias="Content-Length"),
    actor: AuthorizedActor = Depends(get_current_actor),
    service: TenantPolicyService = Depends(get_tenant_policy_service),
) -> TenantPolicyUploadResponse:
    try:
        command = TenantPolicyUploadRequest(
            client_request_id=idempotency_key,
            title=policy_title,
            applicability=PolicyApplicability(
                product_area=product_area,
                jurisdiction=jurisdiction,
                effective_from=effective_from,
                effective_to=effective_to,
            ),
            original_filename=original_filename,
            declared_content_type=request.headers.get("content-type", ""),
            declared_size_bytes=content_length,
        )
    except ValidationError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=error.errors()) from None
    try:
        policy = await service.upload(
            actor=actor,
            tenant_id=actor.tenant_id,
            request=command,
            stream=_stream_request(request),
        )
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None
    except PolicyUploadConflict as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    return TenantPolicyUploadResponse(policy=policy)


# 1. 输入：HTTP 调用方传入的 policy_id、source_version_id、request、actor、service，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 TenantPolicyUploadResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/policies/{policy_id}/versions/{source_version_id}/review",
    response_model=TenantPolicyUploadResponse,
)
async def review_tenant_policy(
    policy_id: UUID,
    source_version_id: UUID,
    request: PolicyReviewRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: PolicyReviewService = Depends(get_policy_review_service),
) -> TenantPolicyUploadResponse:
    try:
        policy = await service.decide(
            actor=actor,
            tenant_id=actor.tenant_id,
            policy_id=policy_id,
            source_version_id=source_version_id,
            decision=request.decision,
            reason=request.reason,
            expected_version=request.expected_version,
        )
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None
    except PolicyReviewConflict as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    return TenantPolicyUploadResponse(policy=policy)


# 1. 输入：HTTP 调用方传入的 request，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AsyncIterator[bytes]；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _stream_request(request: Request) -> AsyncIterator[bytes]:
    async for chunk in request.stream():
        if chunk:
            yield chunk
