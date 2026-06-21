"""
Admin router — evaluation, audit log access, and system administration.

Restricted to ADMIN role only.
Provides:
- Audit log viewing
- System health overview
- Evaluation run triggering
- User/role management stubs (for Phase 9)
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.dependencies import get_current_user, get_audit_service
from app.schemas.audit import AuditLogResponse, AuditLogListResponse
from app.services.audit_service import AuditService

router = APIRouter(prefix="/admin")


def _require_admin(current_user: dict) -> None:
    if current_user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint requires ADMIN role",
        )


@router.get(
    "/audit-logs",
    response_model=AuditLogListResponse,
    summary="Browse immutable audit log",
)
async def list_audit_logs(
    current_user: Annotated[dict, Depends(get_current_user)],
    audit_svc: Annotated[AuditService, Depends(get_audit_service)],
    object_type: str | None = Query(None),
    actor_id: uuid.UUID | None = Query(None),
    action: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> AuditLogListResponse:
    """
    Browse the immutable audit log for the authenticated tenant.
    Supports filtering by object type, actor, and action type.
    Audit records are append-only — no delete or update operations exist.
    """
    _require_admin(current_user)
    return await audit_svc.list_logs(
        tenant_id=current_user["tenant_id"],
        object_type=object_type,
        actor_id=actor_id,
        action=action,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/audit-logs/{log_id}",
    response_model=AuditLogResponse,
    summary="Get audit log entry detail",
)
async def get_audit_log(
    log_id: uuid.UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    audit_svc: Annotated[AuditService, Depends(get_audit_service)],
) -> AuditLogResponse:
    _require_admin(current_user)
    log = await audit_svc.get_log(
        log_id=log_id,
        tenant_id=current_user["tenant_id"],
    )
    if log is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Audit log {log_id} not found",
        )
    return log
