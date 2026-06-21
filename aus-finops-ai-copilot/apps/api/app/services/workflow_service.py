"""
Workflow service — run lifecycle management and human review continuation.

Owns:
  - Querying run/step state from the DB
  - continue_run(): process reviewer decisions (approve/reject/redraft/escalate)

Does NOT own: graph execution (worker/tasks/workflow.py + LangGraph).
The trigger operation lives in CaseService.trigger_workflow so the case
and run records are created atomically in the same session.
"""
import uuid
from datetime import datetime, timezone

import structlog
from sqlalchemy import update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workflow import WorkflowRun, WorkflowStep
from app.models.case import Case, CaseEvent
from app.repositories.workflow_repository import WorkflowRunRepository, WorkflowStepRepository
from app.repositories.review_repository import ReviewRepository
from app.repositories.case_repository import CaseRepository
from app.schemas.workflow import WorkflowRunResponse, WorkflowStepResponse

logger = structlog.get_logger(__name__)


class WorkflowService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.run_repo = WorkflowRunRepository(session)
        self.step_repo = WorkflowStepRepository(session)
        self.review_repo = ReviewRepository(session)
        self.case_repo = CaseRepository(session)

    async def get_run(
        self, run_id: uuid.UUID, tenant_id: str
    ) -> WorkflowRunResponse | None:
        """Fetch a single workflow run — tenant-scoped."""
        run = await self.run_repo.get_by_id_and_tenant(run_id, uuid.UUID(tenant_id))
        if run is None:
            return None
        return self._run_to_response(run)

    async def get_run_steps(
        self, run_id: uuid.UUID, tenant_id: str
    ) -> list[WorkflowStepResponse]:
        """
        Return the ordered node execution trace for a run.
        Verifies tenant access by checking the parent run first.
        """
        run = await self.run_repo.get_by_id_and_tenant(run_id, uuid.UUID(tenant_id))
        if run is None:
            return []
        # 只是判断run_id是否存在
        steps = await self.step_repo.list_for_run(run_id)
        return [self._step_to_response(s) for s in steps]

    async def list_runs_for_case(
        self, case_id: uuid.UUID, tenant_id: str
    ) -> list[WorkflowRunResponse]:
        """Return all workflow runs for a case, newest first."""
        runs = await self.run_repo.list_for_case(case_id, uuid.UUID(tenant_id))
        return [self._run_to_response(r) for r in runs]

    async def continue_run(
        self, run_id: uuid.UUID, tenant_id: str, actor_id: str
    ) -> WorkflowRunResponse | None:
        """
        Process a reviewer's decision and advance the workflow.

        Behaviour per action:
        - approve         → run completed, case resolved
        - reject          → run failed, case returned to open
        - request_redraft → new workflow run queued, case back to in_triage
        - escalate        → run completed as escalated, case escalated

        Validates that the run is in awaiting_review state and that a
        review task with a recorded action exists before proceeding.
        """
        from fastapi import HTTPException, status as http_status

        tenant_uuid = uuid.UUID(tenant_id)
        actor_uuid = uuid.UUID(actor_id)

        # ── 1. Load and validate the run ──────────────────────────────────────
        run = await self.run_repo.get_by_id_and_tenant(run_id, tenant_uuid)
        if run is None:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail=f"Workflow run {run_id} not found",
            )
        if run.status not in ("awaiting_review", "running"):
            raise HTTPException(
                status_code=http_status.HTTP_409_CONFLICT,
                detail=f"Run {run_id} is not awaiting review (status={run.status})",
            )

        # ── 2. Find the associated review task ────────────────────────────────
        from sqlalchemy import select
        from app.models.review import ReviewTask

        stmt = (
            select(ReviewTask)
            .where(
                ReviewTask.run_id == run_id,
                ReviewTask.tenant_id == tenant_uuid,
            )
        )
        result = await self.session.execute(stmt)
        task = result.scalar_one_or_none()

        if task is None:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail=f"No review task found for run {run_id}",
            )
        if task.action is None:
            raise HTTPException(
                status_code=http_status.HTTP_409_CONFLICT,
                detail="Review task has not been actioned yet",
            )

        action = task.action
        case_id = run.case_id
        now = datetime.now(timezone.utc)

        # ── 3. Load the case ──────────────────────────────────────────────────
        case = await self.case_repo.get_by_id_and_tenant(case_id, tenant_uuid)
        if case is None:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail=f"Case {case_id} not found",
            )

        # ── 4. Execute action-specific state transitions ───────────────────────
        if action == "approve":
            await self.session.execute(
                sa_update(WorkflowRun).where(WorkflowRun.run_id == run_id).values(
                    status="completed", final_status="approved", completed_at=now
                )
            )
            case.status = "resolved"
            await self.session.flush()
            self.session.add(CaseEvent(
                case_id=case_id, event_type="review.approved",
                actor_id=actor_uuid,
                payload={"run_id": str(run_id), "task_id": str(task.task_id),
                         "comment": task.comment},
            ))

        elif action == "reject":
            await self.session.execute(
                sa_update(WorkflowRun).where(WorkflowRun.run_id == run_id).values(
                    status="failed", final_status="rejected", completed_at=now
                )
            )
            case.status = "open"
            await self.session.flush()
            self.session.add(CaseEvent(
                case_id=case_id, event_type="review.rejected",
                actor_id=actor_uuid,
                payload={"run_id": str(run_id), "comment": task.comment},
            ))

        elif action == "request_redraft":
            # Mark current run as done, create and enqueue a new run
            await self.session.execute(
                sa_update(WorkflowRun).where(WorkflowRun.run_id == run_id).values(
                    status="completed", final_status="redraft_requested", completed_at=now
                )
            )
            new_run = await self.run_repo.create(
                case_id=case_id,
                tenant_id=tenant_uuid,
                triggered_by=actor_uuid,
                status="queued",
            )
            case.status = "in_triage"
            case.current_run_id = new_run.run_id
            await self.session.flush()
            self.session.add(CaseEvent(
                case_id=case_id, event_type="review.redraft_requested",
                actor_id=actor_uuid,
                payload={"old_run_id": str(run_id), "new_run_id": str(new_run.run_id),
                         "comment": task.comment},
            ))
            # Enqueue the new run
            try:
                from app.celery_client import celery_client
                celery_client.send_task(
                    "worker.tasks.workflow.execute_complaint_workflow",
                    kwargs={
                        "case_id": str(case_id),
                        "run_id": str(new_run.run_id),
                        "tenant_id": tenant_id,
                        "user_id": actor_id,
                    },
                    queue="workflow",
                )
            except Exception:
                logger.warning("celery_enqueue_failed_on_redraft", run_id=str(new_run.run_id))

            await self.session.flush()
            return self._run_to_response(new_run)

        elif action == "escalate":
            await self.session.execute(
                sa_update(WorkflowRun).where(WorkflowRun.run_id == run_id).values(
                    status="completed", final_status="escalated", completed_at=now
                )
            )
            case.status = "escalated"
            await self.session.flush()
            self.session.add(CaseEvent(
                case_id=case_id, event_type="review.escalated",
                actor_id=actor_uuid,
                payload={"run_id": str(run_id), "escalation_reason": task.escalation_reason,
                         "comment": task.comment},
            ))
        else:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unknown review action: {action}",
            )

        await self.session.flush()
        logger.info(
            "workflow.continued",
            run_id=str(run_id), action=action, case_id=str(case_id)
        )
        # Re-fetch updated run to return current state
        updated_run = await self.run_repo.get_by_id_and_tenant(run_id, tenant_uuid)
        return self._run_to_response(updated_run)

    # ── Private helpers ────────────────────────────────────────────────────────

    def _run_to_response(self, run: WorkflowRun) -> WorkflowRunResponse:
        return WorkflowRunResponse(
            run_id=run.run_id,
            case_id=run.case_id,
            status=run.status,
            triggered_by=run.triggered_by,
            started_at=run.started_at,
            completed_at=run.completed_at,
            current_node=run.current_node,
            langsmith_trace_url=run.langsmith_trace_url,
            risk_flags=run.risk_flags or [],
            review_required=run.review_required,
            error_message=run.error_message,
            state_snapshot=run.state_snapshot,
        )

    def _step_to_response(self, step: WorkflowStep) -> WorkflowStepResponse:
        return WorkflowStepResponse(
            step_id=step.step_id,
            run_id=step.run_id,
            node_name=step.node_name,
            status=step.status,
            input_summary=step.input_snapshot,
            output_summary=step.output_snapshot,
            tool_calls=step.tool_calls or [],
            started_at=step.started_at,
            completed_at=step.completed_at,
            duration_ms=step.duration_ms,
            error=step.error,
        )
