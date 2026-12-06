# ruff: noqa: B008
"""Tenant- and resource-scoped Case list projections."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.models.conversation import Case
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.cases import CaseListResponse, CaseProjection
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.conversation_service import ConversationService

router = APIRouter(tags=["cases"])


# 1. 输入：HTTP 调用方传入的 actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 CaseProjection；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/api/v1/cases", response_model=CaseProjection, status_code=status.HTTP_201_CREATED)
async def create_case(
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> CaseProjection:
    authorization = AuthorizationService(SecurityRepository(session))
    try:
        await session.rollback()
        case, _ = await ConversationService(
            session=session,
            authorization=authorization,
            message_protector=None,
        ).create_case_for_creator(actor=actor)
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None
    return CaseProjection(
        case_id=case.case_id,
        technical_state=case.technical_state,
        version=case.version,
        created_at=case.created_at,
        updated_at=case.updated_at,
    )


# 1. 输入：HTTP 调用方传入的 actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 CaseListResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/cases", response_model=CaseListResponse)
async def list_cases(
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> CaseListResponse:
    authorization = AuthorizationService(SecurityRepository(session))
    try:
        await authorization.require(actor, Permission.CASE_READ)
        authorized_ids = authorization.authorized_case_ids(actor).subquery()
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None

    cases = (
        await session.scalars(
            select(Case)
            .where(Case.tenant_id == actor.tenant_id, Case.case_id.in_(select(authorized_ids.c.resource_id)))
            .order_by(Case.updated_at.desc(), Case.case_id)
        )
    ).all()
    return CaseListResponse(
        cases=tuple(
            CaseProjection(
                case_id=case.case_id,
                technical_state=case.technical_state,
                version=case.version,
                created_at=case.created_at,
                updated_at=case.updated_at,
            )
            for case in cases
        )
    )
