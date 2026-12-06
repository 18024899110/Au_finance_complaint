# ruff: noqa: B008
"""Case-scoped Evidence Ledger reads and controlled human attestation."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.repositories.evidence_repository import EvidenceRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.evidence import (
    AttestationResponse,
    CreateAttestationRequest,
    EvidenceListResponse,
    EvidenceProjection,
)
from apps.api.app.security.authorization import AuthorizationService, ResourceNotFound, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor, HumanRole, ResourceType
from apps.api.app.services.human_attestation_service import (
    HumanAttestationConflict,
    HumanAttestationRequest,
    HumanAttestationService,
)

router = APIRouter(tags=["evidence"])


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


# 1. 输入：HTTP 调用方传入的 item、source_view_receipt_id，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 EvidenceProjection；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
def _projection(
    item: EvidenceItem, *, source_view_receipt_id: UUID | None = None
) -> EvidenceProjection:
    return EvidenceProjection(
        evidence_id=item.evidence_id,
        source_id=item.source_id,
        source_version_id=item.source_version_id,
        statement=item.statement,
        claim_type=item.claim_type,
        verification_status=item.verification_status,
        extraction_quality=item.extraction_quality,
        materiality=item.materiality,
        lifecycle_status=item.lifecycle_status,
        locator=item.locator,
        valid_from=item.valid_from,
        valid_to=item.valid_to,
        created_at=item.created_at,
        source_view_receipt_id=source_view_receipt_id,
    )


# 1. 输入：HTTP 调用方传入的 session、tenant_id、case_id、evidence_id，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 EvidenceItem；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _load_active_item(
    *, session: AsyncSession, tenant_id: UUID, case_id: UUID, evidence_id: UUID
) -> EvidenceItem:
    item = await session.scalar(
        select(EvidenceItem).where(
            EvidenceItem.tenant_id == tenant_id,
            EvidenceItem.case_id == case_id,
            EvidenceItem.evidence_id == evidence_id,
            EvidenceItem.lifecycle_status == "active",
        )
    )
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    return item


# 1. 输入：HTTP 调用方传入的 case_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 EvidenceListResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/cases/{case_id}/evidence", response_model=EvidenceListResponse)
async def list_evidence(
    case_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> EvidenceListResponse:
    await _require_case_permission(
        session=session, actor=actor, case_id=case_id, permission=Permission.EVIDENCE_READ
    )
    evidence = await EvidenceRepository(session).list_active_for_case(
        tenant_id=actor.tenant_id, case_id=case_id
    )
    return EvidenceListResponse(evidence=tuple(_projection(item) for item in evidence))


# 1. 输入：HTTP 调用方传入的 case_id、evidence_id、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 EvidenceProjection；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/cases/{case_id}/evidence/{evidence_id}", response_model=EvidenceProjection)
async def get_evidence(
    case_id: UUID,
    evidence_id: UUID,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> EvidenceProjection:
    await _require_case_permission(
        session=session, actor=actor, case_id=case_id, permission=Permission.EVIDENCE_READ
    )
    item = await _load_active_item(
        session=session, tenant_id=actor.tenant_id, case_id=case_id, evidence_id=evidence_id
    )
    projection = _projection(item)
    if HumanRole.COMPLIANCE_REVIEWER in actor.roles:
        source_version_id = item.source_version_id
        await session.rollback()
        receipt = await HumanAttestationService(
            session=session, authorization=AuthorizationService(SecurityRepository(session))
        ).record_source_version_view(actor=actor, source_version_id=source_version_id)
        return projection.model_copy(update={"source_view_receipt_id": receipt.source_view_receipt_id})
    return projection


# 1. 输入：HTTP 调用方传入的 case_id、evidence_id、request、actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AttestationResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post(
    "/api/v1/cases/{case_id}/evidence/{evidence_id}/attestations",
    response_model=AttestationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def attest_evidence(
    case_id: UUID,
    evidence_id: UUID,
    request: CreateAttestationRequest,
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> AttestationResponse:
    await _require_case_permission(
        session=session, actor=actor, case_id=case_id, permission=Permission.EVIDENCE_ATTEST
    )
    await _load_active_item(
        session=session, tenant_id=actor.tenant_id, case_id=case_id, evidence_id=evidence_id
    )
    await session.rollback()
    try:
        result = await HumanAttestationService(
            session=session, authorization=AuthorizationService(SecurityRepository(session))
        ).attest(
            actor=actor,
            request=HumanAttestationRequest(
                target_evidence_id=evidence_id,
                source_view_receipt_id=request.source_view_receipt_id,
                external_system_category=request.external_system_category,
                external_reference=request.external_reference,
                signed_statement=request.signed_statement,
                signed_reason=request.signed_reason,
            ),
        )
    except AuthorizationDenied:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None
    except HumanAttestationConflict as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from None
    return AttestationResponse(
        attestation_id=result.attestation_id,
        attestation_evidence_id=result.attestation_evidence_id,
    )
