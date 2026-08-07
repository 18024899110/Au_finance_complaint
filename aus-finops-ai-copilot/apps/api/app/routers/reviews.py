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

from app.dependencies import get_review_service, require_permission
from app.schemas.reviews import (
    ReviewActionRequest,
    ReviewListResponse,
    ReviewTaskResponse,
)
from app.security.permissions import Permission
from app.security.types import AuthorizedActor
from app.services.review_service import ReviewService

router = APIRouter(prefix="/reviews")

@router.get(
    "/queue",
    response_model=ReviewListResponse,
    summary="Get pending review queue",
)
async def get_review_queue(
    actor: Annotated[AuthorizedActor, Depends(require_permission(Permission.REVIEW_READ))],
    review_svc: Annotated[ReviewService, Depends(get_review_service)],
) -> ReviewListResponse:
    """
    Returns review tasks pending action, scoped to the authenticated tenant.
    Sorted by SLA priority — highest-risk cases first.
    """
    return await review_svc.get_queue(
        tenant_id=str(actor.tenant_id),
    )


@router.get(
    "/tasks/{task_id}",
    response_model=ReviewTaskResponse,
    summary="Get review task detail",
)
async def get_review_task(
    task_id: uuid.UUID,
    actor: Annotated[AuthorizedActor, Depends(require_permission(Permission.REVIEW_READ))],
    review_svc: Annotated[ReviewService, Depends(get_review_service)],
) -> ReviewTaskResponse:
    task = await review_svc.get_task(
        task_id=task_id,
        tenant_id=str(actor.tenant_id),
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
    actor: Annotated[AuthorizedActor, Depends(require_permission(Permission.REVIEW_SUBMIT))],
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
    return await review_svc.submit_action(
        task_id=task_id,
        tenant_id=str(actor.tenant_id),
        reviewer_id=str(actor.actor_id),
        payload=body,
    )
