# ruff: noqa: B008
"""Read only, Case-scoped Compliance result projection."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.compliance_service import ComplianceScopeError, ComplianceService
from packages.schemas.compliance import EffectiveComplianceResult

router = APIRouter(tags=["compliance"])


# 1. 输入：HTTP 调用方传入的 draft_version_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 EffectiveComplianceResult；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/drafts/{draft_version_id}/compliance", response_model=EffectiveComplianceResult)
async def get_compliance(
    draft_version_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> EffectiveComplianceResult:
    try:
        return await ComplianceService(session, rulesets={}).get_effective_result(
            actor=actor, draft_version_id=draft_version_id
        )
    except (AuthorizationDenied, ComplianceScopeError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None
