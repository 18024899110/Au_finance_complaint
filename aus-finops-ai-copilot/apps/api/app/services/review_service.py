"""
Review service — human review queue management.

The review queue is populated by the risk guardrail LangGraph node when
review_required=True. Reviewers submit approve / reject / request_redraft / escalate
decisions. This service records the decision and triggers downstream state transitions.

Phase 7 will add: LangGraph resume after approval, redraft triggering,
escalation routing to compliance_lead.
"""
import math
import uuid

import structlog
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.review import ReviewTask
from app.repositories.review_repository import ReviewRepository
from app.repositories.audit_repository import AuditRepository
from app.schemas.reviews import ReviewTaskResponse, ReviewListResponse, ReviewActionRequest

logger = structlog.get_logger(__name__)


class ReviewService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.review_repo = ReviewRepository(session)
        self.audit_repo = AuditRepository(session)

    async def get_queue(
        self,
        tenant_id: str,
        page: int = 1,
        page_size: int = 25,
    ) -> ReviewListResponse:
        """
        Return pending review tasks sorted oldest-first (highest SLA risk first).
        Called on the review queue page.
        """
        tenant_uuid = uuid.UUID(tenant_id)
        offset = (page - 1) * page_size

        tasks, total = await self.review_repo.list_pending(
            tenant_id=tenant_uuid,
            offset=offset,
            limit=page_size,
        )

        return ReviewListResponse(
            items=[self._to_response(t) for t in tasks],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_task(
        self, task_id: uuid.UUID, tenant_id: str
    ) -> ReviewTaskResponse | None:
        """Fetch a single review task — tenant-scoped."""
        task = await self.review_repo.get_by_id_and_tenant(task_id, uuid.UUID(tenant_id))
        if task is None:
            return None
        return self._to_response(task)

    async def submit_action(
        self,
        task_id: uuid.UUID,
        tenant_id: str,
        reviewer_id: str,
        payload: ReviewActionRequest,
    ) -> ReviewTaskResponse:
        """
        Record a reviewer decision against a pending review task.

        Validates:
        - Task exists and belongs to tenant
        - Task is in a state that accepts actions (pending or in_review)
        - edited_draft only allowed on approve/request_redraft

        Records an immutable audit event for compliance.

        Triggers the deterministic workflow continuation after the review
        decision is persisted.
        """
        tenant_uuid = uuid.UUID(tenant_id)
        reviewer_uuid = uuid.UUID(reviewer_id)

        task = await self.review_repo.get_by_id_and_tenant(task_id, tenant_uuid)
        if task is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Review task {task_id} not found",
            )

        if task.status not in ("pending", "in_review"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Task {task_id} is already {task.status} — cannot re-action",
            )

        # edited_draft only meaningful when approving or requesting redraft
        if payload.edited_draft and payload.action not in ("approve", "request_redraft"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="edited_draft is only valid with action 'approve' or 'request_redraft'",
            )

        before = {
            "status": task.status,
            "action": task.action,
            "reviewer_id": str(task.reviewer_id) if task.reviewer_id else None,
        }

        task = await self.review_repo.record_action(
            task=task,
            action=payload.action,
            reviewer_id=reviewer_uuid,
            comment=payload.comment,
            edited_draft=payload.edited_draft,
        )

        # Immutable audit record
        await self.audit_repo.append(
            tenant_id=tenant_uuid,
            actor_id=reviewer_uuid,
            actor_role="reviewer",
            action=f"review.{payload.action}",
            object_type="review_task",
            object_id=str(task_id),
            before_summary=before,
            after_summary={
                "status": task.status,
                "action": payload.action,
                "reviewer_id": reviewer_id,
                "has_comment": payload.comment is not None,
                "has_edited_draft": payload.edited_draft is not None,
            },
        )

        logger.info(
            "review_action_submitted",
            task_id=str(task_id),
            action=payload.action,
            reviewer_id=reviewer_id,
            tenant_id=tenant_id,
        )

        workflow_service_cls = globals().get("WorkflowService")
        if workflow_service_cls is None:
            from app.services.workflow_service import WorkflowService as workflow_service_cls

        workflow_service = workflow_service_cls(self.session)
        await workflow_service.continue_run(
            run_id=task.run_id,
            tenant_id=tenant_id,
            actor_id=reviewer_id,
        )

        return self._to_response(task)

    # ── Private helpers ────────────────────────────────────────────────────────

    def _to_response(self, task: ReviewTask) -> ReviewTaskResponse:
        return ReviewTaskResponse(
            task_id=task.task_id,
            case_id=task.case_id,
            run_id=task.run_id,
            status=task.status,
            action=task.action,
            reviewer_id=task.reviewer_id,
            comment=task.comment,
            risk_flags=task.risk_flags or [],
            escalation_reason=task.escalation_reason,
            created_at=task.created_at,
            updated_at=task.updated_at,
        )
