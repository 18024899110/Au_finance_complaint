# ruff: noqa: B008
"""System-Administrator-only metadata routes for optional experience enablement."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.models.experience_operations import TenantExperienceFeatureConfig
from apps.api.app.schemas.tenant_experience_configuration import (
    ExperienceFeatureApprovalRequest,
    ExperienceFeatureEnableRequest,
    ExperienceFeatureKillSwitchRequest,
    ExperienceFeatureMetadata,
)
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.tenant_experience_configuration_service import (
    TenantExperienceConfigurationConflict,
    TenantExperienceConfigurationService,
)
from packages.schemas.experience import TenantExperienceFeatureConfigRef

router = APIRouter(tags=["tenant-experience-feature"])


# 1. 输入：HTTP 调用方传入的 session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 TenantExperienceConfigurationService；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def get_tenant_experience_configuration_service(
    session: AsyncSession = Depends(get_session),
) -> TenantExperienceConfigurationService:
    return TenantExperienceConfigurationService(session)


# 1. 输入：HTTP 调用方传入的 tenant_id、request、actor、service、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ExperienceFeatureMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/tenants/{tenant_id}/experience-feature/enable",
    response_model=ExperienceFeatureMetadata,
    status_code=status.HTTP_202_ACCEPTED,
)
async def propose_enablement(
    tenant_id: UUID,
    request: ExperienceFeatureEnableRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: TenantExperienceConfigurationService = Depends(get_tenant_experience_configuration_service),
    session: AsyncSession = Depends(get_session),
) -> ExperienceFeatureMetadata:
    proposal_id = await _command(
        lambda: service.propose(
            actor=actor,
            tenant_id=tenant_id,
            candidate_config=request.config,
            evaluation_report_id=request.evaluation_report_id,
            evaluation_report_hash=request.evaluation_report_hash,
            operation_id=request.operation_id,
        )
    )
    config = await _config(session, tenant_id=tenant_id, proposal_id=proposal_id)
    return _metadata(config)


# 1. 输入：HTTP 调用方传入的 tenant_id、proposal_id、request、actor、service、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ExperienceFeatureMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/tenants/{tenant_id}/experience-feature/proposals/{proposal_id}/approve",
    response_model=ExperienceFeatureMetadata,
)
async def approve_enablement(
    tenant_id: UUID,
    proposal_id: UUID,
    request: ExperienceFeatureApprovalRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: TenantExperienceConfigurationService = Depends(get_tenant_experience_configuration_service),
    session: AsyncSession = Depends(get_session),
) -> ExperienceFeatureMetadata:
    config_ref = await _command(
        lambda: service.approve_and_activate(
            actor=actor,
            proposal_id=proposal_id,
            expected_proposal_version=request.expected_proposal_version,
            evaluation_report_hash=request.evaluation_report_hash,
            operation_id=request.operation_id,
        )
    )
    config = await _config(session, tenant_id=tenant_id, proposal_id=proposal_id)
    return _metadata(config, config_ref)


# 1. 输入：HTTP 调用方传入的 tenant_id、request、actor、service、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ExperienceFeatureMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/api/v1/tenants/{tenant_id}/experience-feature/kill-switch", response_model=ExperienceFeatureMetadata)
async def kill_switch(
    tenant_id: UUID,
    request: ExperienceFeatureKillSwitchRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: TenantExperienceConfigurationService = Depends(get_tenant_experience_configuration_service),
    session: AsyncSession = Depends(get_session),
) -> ExperienceFeatureMetadata:
    config_ref = await _command(
        lambda: service.activate_kill_switch(
            actor=actor,
            tenant_id=tenant_id,
            reason_code=request.reason_code,
            operation_id=request.operation_id or uuid4(),
        )
    )
    config = await _latest_config(session, tenant_id)
    if config is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="experience_feature_config_not_found")
    return _metadata(config, config_ref)


# 1. 输入：HTTP 调用方传入的 tenant_id、request、actor、service、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ExperienceFeatureMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/tenants/{tenant_id}/experience-feature/kill-switch/restore-request",
    response_model=ExperienceFeatureMetadata,
)
async def request_kill_switch_restore(
    tenant_id: UUID,
    request: ExperienceFeatureKillSwitchRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: TenantExperienceConfigurationService = Depends(get_tenant_experience_configuration_service),
    session: AsyncSession = Depends(get_session),
) -> ExperienceFeatureMetadata:
    config_ref = await _command(
        lambda: service.request_kill_switch_restore(
            actor=actor, tenant_id=tenant_id, reason_code=request.reason_code
        )
    )
    config = await _latest_config(session, tenant_id)
    if config is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="experience_feature_config_not_found")
    return _metadata(config, config_ref)


# 1. 输入：HTTP 调用方传入的 tenant_id、request、actor、service、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ExperienceFeatureMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/tenants/{tenant_id}/experience-feature/kill-switch/restore",
    response_model=ExperienceFeatureMetadata,
)
async def restore_kill_switch(
    tenant_id: UUID,
    request: ExperienceFeatureKillSwitchRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: TenantExperienceConfigurationService = Depends(get_tenant_experience_configuration_service),
    session: AsyncSession = Depends(get_session),
) -> ExperienceFeatureMetadata:
    config_ref = await _command(
        lambda: service.restore_kill_switch(
            actor=actor,
            tenant_id=tenant_id,
            reason_code=request.reason_code,
            operation_id=request.operation_id or uuid4(),
            evaluation_report_hash=request.evaluation_report_hash,
        )
    )
    config = await _latest_config(session, tenant_id)
    if config is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="experience_feature_config_not_found")
    return _metadata(config, config_ref)


# 1. 输入：HTTP 调用方传入的 tenant_id、actor、service、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ExperienceFeatureMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/tenants/{tenant_id}/experience-feature", response_model=ExperienceFeatureMetadata)
async def get_feature_metadata(
    tenant_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    service: TenantExperienceConfigurationService = Depends(get_tenant_experience_configuration_service),
    session: AsyncSession = Depends(get_session),
) -> ExperienceFeatureMetadata:
    await _command(lambda: service.get_metadata(actor=actor, tenant_id=tenant_id))
    config = await _latest_config(session, tenant_id)
    if config is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    return _metadata(config)


# 1. 输入：HTTP 调用方传入的 session、tenant_id、proposal_id，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 TenantExperienceFeatureConfig；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _config(
    session: AsyncSession, *, tenant_id: UUID, proposal_id: UUID
) -> TenantExperienceFeatureConfig:
    config = await session.scalar(
        select(TenantExperienceFeatureConfig).where(
            TenantExperienceFeatureConfig.tenant_id == tenant_id,
            TenantExperienceFeatureConfig.feature_config_id == proposal_id,
        )
    )
    if not isinstance(config, TenantExperienceFeatureConfig):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    return config


# 1. 输入：HTTP 调用方传入的 session、tenant_id，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 TenantExperienceFeatureConfig | None；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _latest_config(session: AsyncSession, tenant_id: UUID) -> TenantExperienceFeatureConfig | None:
    value = await session.scalar(
        select(TenantExperienceFeatureConfig)
        .where(TenantExperienceFeatureConfig.tenant_id == tenant_id)
        .order_by(TenantExperienceFeatureConfig.created_at.desc())
        .limit(1)
    )
    return value if isinstance(value, TenantExperienceFeatureConfig) else None


# 1. 输入：HTTP 调用方传入的 config、config_ref，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 ExperienceFeatureMetadata；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def _metadata(
    config: TenantExperienceFeatureConfig,
    config_ref: TenantExperienceFeatureConfigRef | None = None,
) -> ExperienceFeatureMetadata:
    return ExperienceFeatureMetadata(
        proposal_id=config.feature_config_id,
        config=config_ref or TenantExperienceFeatureConfigRef(
            tenant_id=config.tenant_id,
            config_version_id=config.config_version_id,
            enabled=config.enabled,
            kill_switch_active=config.kill_switch_active,
            privacy_detector_policy_id=config.privacy_detector_policy_id,
            generalization_policy_id=config.generalization_policy_id,
            reidentification_policy_id=config.reidentification_policy_id,
            generation_config_id=config.generation_config_id,
            cooling_off_policy_id=config.cooling_off_policy_id,
            rescan_policy_id=config.rescan_policy_id,
            retention_policy_id=config.retention_policy_id,
            retrieval_policy_id=config.retrieval_policy_id,
            quota_policy_id=config.quota_policy_id,
            four_eyes_approval_id=config.four_eyes_approval_id,
        ),
        status=config.status,
        version=config.version,
        evaluation_report_id=config.evaluation_report_id,
    )


# 1. 输入：HTTP 调用方传入的 callback，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 T；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _command[T](callback: Callable[[], Awaitable[T]]) -> T:
    try:
        return await callback()
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None
    except TenantExperienceConfigurationConflict as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
