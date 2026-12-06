# ruff: noqa: B008
"""No-search API projections for historical experience governance.

Only Compliance can read items already used by the current Run.  Tenant-wide free-form experience
search has no HTTP route: Q&A and Draft receive it only through the Tool Gateway.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.models.conversation import AgentRun
from apps.api.app.models.experience_usage import ExperienceUsage, ExperienceUsageItem
from apps.api.app.models.historical_experience import ExperienceVersion
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.historical_experiences import (
    LegacyHistoricalCaseRetirement,
    UsedExperienceReference,
    UsedExperienceReferencesResponse,
)
from apps.api.app.security.authorization import AuthorizationService, ResourceNotFound, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import (
    AuthorizationDenied,
    has_base_permission,
    require_human_actor,
)
from apps.api.app.security.types import AuthorizedActor, HumanRole, ResourceType

router = APIRouter(tags=["historical-experiences"])


# 1. 输入：HTTP 调用方传入的 run_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 UsedExperienceReferencesResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get(
    "/api/v1/runs/{run_id}/experience-references",
    response_model=UsedExperienceReferencesResponse,
)
async def get_current_run_used_references(
    run_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> UsedExperienceReferencesResponse:
    require_human_actor(actor)
    if HumanRole.COMPLIANCE_REVIEWER not in actor.roles or not has_base_permission(
        actor, Permission.EXPERIENCE_PRIVACY_READ
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied")
    run = await session.scalar(
        select(AgentRun).where(AgentRun.tenant_id == actor.tenant_id, AgentRun.run_id == run_id)
    )
    if not isinstance(run, AgentRun):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    try:
        await AuthorizationService(SecurityRepository(session)).require(
            actor, Permission.EVIDENCE_READ, ResourceRef(ResourceType.CASE, run.case_id)
        )
    except (AuthorizationDenied, ResourceNotFound):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None
    rows = (
        await session.execute(
            select(ExperienceUsageItem, ExperienceVersion)
            .join(ExperienceUsage, ExperienceUsage.usage_id == ExperienceUsageItem.usage_id)
            .join(ExperienceVersion, ExperienceVersion.version_id == ExperienceUsageItem.version_id)
            .where(
                ExperienceUsage.tenant_id == actor.tenant_id,
                ExperienceUsage.run_id == run_id,
                ExperienceUsageItem.tenant_id == actor.tenant_id,
                ExperienceVersion.tenant_id == actor.tenant_id,
            )
            .order_by(ExperienceUsage.created_at, ExperienceUsageItem.rank)
        )
    ).all()
    return UsedExperienceReferencesResponse(
        run_id=run_id,
        references=tuple(
            UsedExperienceReference(
                version_id=version.version_id,
                content_hash=version.content_hash,
                rank=item.rank,
                relevance_band=item.relevance_band,
                adopted=item.adopted,
                affected_draft=item.affected_draft,
                sanitized_text=version.canonical_search_text,
            )
            for item, version in rows
        ),
    )


# 1. 输入：HTTP 调用方传入的 无显式参数，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 LegacyHistoricalCaseRetirement；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/historical-cases",
    response_model=LegacyHistoricalCaseRetirement,
    status_code=status.HTTP_410_GONE,
)
async def retire_legacy_historical_case_upload() -> LegacyHistoricalCaseRetirement:
    """Retire the legacy upload category without disclosing whether old data exists."""

    return LegacyHistoricalCaseRetirement()
