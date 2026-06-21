"""
Cases router — complaint case lifecycle management.

Provides endpoints for:
- Creating and updating complaint cases
- Listing cases with filters
- Retrieving case detail
- Attaching evidence files to a case
- Retrieving case event timeline
- Triggering the AI workflow for a case

Authorization: all endpoints require authenticated user with operator or reviewer role.
Tenant scoping is enforced at the service layer — agents never bypass this.
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.dependencies import get_current_user, get_case_service, require_roles
# 从dependencies.py中导入get_current_user和get_case_service 属于入口函数

from app.schemas.cases import (
    CaseCreateRequest,
    CaseUpdateRequest,
    CaseResponse,
    CaseListResponse,
    CaseEventResponse,
    CaseSummaryResponse,
)
from app.services.case_service import CaseService

router = APIRouter(prefix="/cases")


@router.post(
    "",
    response_model=CaseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new complaint case",
)
async def create_case(
    body: CaseCreateRequest,
    current_user: Annotated[dict, Depends(require_roles("operator"))],
    case_svc: Annotated[CaseService, Depends(get_case_service)],
) -> CaseResponse:
    """
    Create a new complaint case for the authenticated user's tenant.
    Records intake metadata, complaint text, and channel information.
    Emits a CASE_CREATED audit event.
    """
    return await case_svc.create_case(
        payload=body,
        operator_id=current_user["user_id"],
        tenant_id=current_user["tenant_id"],
    )


@router.get(
    "",
    response_model=CaseListResponse,
    summary="List complaint cases with filters",
)
async def list_cases(
    current_user: Annotated[dict, Depends(get_current_user)],
    case_svc: Annotated[CaseService, Depends(get_case_service)],
    status_filter: str | None = Query(None, alias="status"),
    priority: str | None = Query(None),
    product_area: str | None = Query(None),
    assigned_to: uuid.UUID | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
) -> CaseListResponse:
    """
    Return paginated list of cases scoped to the authenticated tenant.
    Supports filtering by status, priority, product area, and assignee.
    """
    return await case_svc.list_cases(
        tenant_id=current_user["tenant_id"],
        status_filter=status_filter,
        priority=priority,
        product_area=product_area,
        assigned_to=assigned_to,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{case_id}",
    response_model=CaseResponse,
    summary="Get complaint case detail",
)
async def get_case(
    case_id: uuid.UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    case_svc: Annotated[CaseService, Depends(get_case_service)],
) -> CaseResponse:
    """
    Return full detail of a single case, including the current draft,
    citations, risk flags, and evidence summary.
    Tenant-scoped — returns 404 if case belongs to a different tenant.
    """
    case = await case_svc.get_case(
        case_id=case_id,
        tenant_id=current_user["tenant_id"],
    )
    if case is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case {case_id} not found",
        )
    return case


@router.patch(
    "/{case_id}",
    response_model=CaseResponse,
    summary="Update case metadata",
)
async def update_case(
    case_id: uuid.UUID,
    body: CaseUpdateRequest,
    current_user: Annotated[dict, Depends(require_roles("operator"))],
    case_svc: Annotated[CaseService, Depends(get_case_service)],
) -> CaseResponse:
    """
    Update mutable fields on a case (metadata, urgency, assignment).
    Emits a CASE_UPDATED audit event with before/after diff.
    """
    case = await case_svc.update_case(
        case_id=case_id,
        tenant_id=current_user["tenant_id"],
        payload=body,
        actor_id=current_user["user_id"],
    )
    if case is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case {case_id} not found",
        )
    return case


@router.get(
    "/{case_id}/events",
    response_model=list[CaseEventResponse],
    summary="Get case event timeline",
)
async def get_case_events(
    case_id: uuid.UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    case_svc: Annotated[CaseService, Depends(get_case_service)],
) -> list[CaseEventResponse]:
    """
    Return the full event timeline for a case in chronological order.
    Includes intake, AI workflow steps, review actions, and status changes.
    """
    return await case_svc.get_case_events(
        case_id=case_id,
        tenant_id=current_user["tenant_id"],
    )


@router.post(
    "/{case_id}/run-workflow",
    response_model=CaseSummaryResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Trigger AI workflow for a case",
)
async def trigger_workflow(
    case_id: uuid.UUID,
    current_user: Annotated[dict, Depends(require_roles("operator"))],
    case_svc: Annotated[CaseService, Depends(get_case_service)],
) -> CaseSummaryResponse:
    """
    Enqueue the LangGraph complaint-analysis workflow for this case.
    Returns immediately with run_id; poll /workflow/runs/{run_id} for status.
    Requires OPERATOR or REVIEWER role.
    """
    return await case_svc.trigger_workflow(
        case_id=case_id,
        tenant_id=current_user["tenant_id"],
        actor_id=current_user["user_id"],
    )
