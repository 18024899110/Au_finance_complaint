"""
Reviews router — human review workflow.

Handles reviewer actions on AI-generated drafts:
- Approve
- Reject (with reason)
- Request redraft
- Escalate to specialist
- Leave review notes
- Edit draft before approval

This is a deterministic backend layer — authorization and audit logging
happen here, NOT inside the agent.
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies import get_current_user, get_review_service
from app.schemas.reviews import (
    ReviewActionRequest,
    ReviewTaskResponse,
    ReviewListResponse,
)
from app.services.review_service import ReviewService

router = APIRouter(prefix="/reviews")

REVIEWER_ROLES = {"reviewer", "admin", "compliance_lead"}


def _require_reviewer(current_user: dict) -> None:
    if current_user.get("role") not in REVIEWER_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This action requires REVIEWER, ADMIN, or COMPLIANCE_LEAD role",
        )


@router.get(
    "/queue",
    response_model=ReviewListResponse,
    summary="Get pending review queue",
)
async def get_review_queue(
    current_user: Annotated[dict, Depends(get_current_user)],
    review_svc: Annotated[ReviewService, Depends(get_review_service)],
) -> ReviewListResponse:
    """
    Returns review tasks pending action, scoped to the authenticated tenant.
    Sorted by SLA priority — highest-risk cases first.
    """
    _require_reviewer(current_user)
    return await review_svc.get_queue(
        tenant_id=current_user["tenant_id"],
    )


@router.get(
    "/tasks/{task_id}",
    response_model=ReviewTaskResponse,
    summary="Get review task detail",
)
async def get_review_task(
    task_id: uuid.UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    review_svc: Annotated[ReviewService, Depends(get_review_service)],
) -> ReviewTaskResponse:
    _require_reviewer(current_user)
    task = await review_svc.get_task(
        task_id=task_id,
        tenant_id=current_user["tenant_id"],
    )
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Review task {task_id} not found",
        )
    return task


@router.post(
    "/tasks/{task_id}/action",
    response_model=ReviewTaskResponse,
    summary="Submit review decision",
)
async def submit_review_action(
    task_id: uuid.UUID,
    body: ReviewActionRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    review_svc: Annotated[ReviewService, Depends(get_review_service)],
) -> ReviewTaskResponse:
    """
    Submit a review decision: approve | reject | request_redraft | escalate.

    - approve: marks case as reviewer-approved, moves to finalization
    - reject: returns case to operator with rejection reason
    - request_redraft: re-queues the AI workflow with reviewer guidance
    - escalate: routes to specialist queue with escalation reason

    All decisions are persisted as immutable audit events.
    """
    _require_reviewer(current_user)
    return await review_svc.submit_action(
        task_id=task_id,
        tenant_id=current_user["tenant_id"],
        reviewer_id=current_user["user_id"],
        payload=body,
    )
