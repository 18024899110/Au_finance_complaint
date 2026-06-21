"""
Workflow execution Celery task — bridges Celery and LangGraph.

execute_complaint_workflow():
  1. Load case from DB → populate initial ComplaintWorkflowState
  2. Mark WorkflowRun as "running"
  3. Build the 13-node LangGraph via build_complaint_graph()
  4. Invoke the compiled graph (synchronous execution)
  5. Commit all node writes; handle errors with run status rollback

LangSmith tracing is enabled when LANGSMITH_TRACING_ENABLED=true and
LANGSMITH_API_KEY is set — LangChain picks these up automatically.
"""
import os
import uuid
from datetime import datetime, timezone

import structlog
from celery import Task

from worker.celery_app import celery_app

logger = structlog.get_logger(__name__)


# ── Sync DB session (psycopg2 — Celery is synchronous) ───────────────────────

def _get_sync_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    db_url = os.environ.get("DATABASE_URL", "").replace(
        "postgresql+asyncpg://", "postgresql://"
    )
    if not db_url:
        raise RuntimeError("DATABASE_URL environment variable not set")

    engine = create_engine(db_url, pool_pre_ping=True, pool_size=1, max_overflow=0)
    Session = sessionmaker(bind=engine)
    return Session()


def _setup_langsmith() -> None:
    """Forward LANGSMITH_ env vars to the LANGCHAIN_ names LangChain expects."""
    if os.environ.get("LANGSMITH_TRACING_ENABLED", "").lower() in ("true", "1"):
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ.setdefault(
            "LANGCHAIN_PROJECT",
            os.environ.get("LANGSMITH_PROJECT", "aus-finops-complaint-workflow"),
        )
        if key := os.environ.get("LANGSMITH_API_KEY"):
            os.environ.setdefault("LANGCHAIN_API_KEY", key)


def _mark_run_failed(run_id: str, error: str) -> None:
    """Best-effort: update WorkflowRun to failed after a crash."""
    #就是修改workflow数据库 标注这个workflow run 失败了
    try:
        from sqlalchemy import update as sa_update
        from app.models.workflow import WorkflowRun

        session = _get_sync_session()
        try:
            session.execute(
                sa_update(WorkflowRun)
                .where(WorkflowRun.run_id == uuid.UUID(run_id))
                .values(
                    status="failed",
                    error_message=error[:2000],
                    completed_at=datetime.now(timezone.utc),
                )
            )
            session.commit()
        finally:
            session.close()
    except Exception:
        logger.exception("workflow._mark_run_failed.error", run_id=run_id)


# ── Base task class ───────────────────────────────────────────────────────────

class BaseWorkflowTask(Task):
    """Fallback error handler: mark run as failed if the task raises unexpectedly."""

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        run_id = kwargs.get("run_id") or (args[1] if len(args) > 1 else None)
        if run_id:
            _mark_run_failed(run_id, str(exc))
        #就是在失败的时候一定要拿到run_id 然后标注这个workflow run 失败了


# ── Celery task ───────────────────────────────────────────────────────────────

@celery_app.task(
    bind=True,
    base=BaseWorkflowTask,
    name="worker.tasks.workflow.execute_complaint_workflow",
    max_retries=1,
    default_retry_delay=10,
    soft_time_limit=600,   # 10 min max — LLM calls can be slow
    time_limit=660,
)
def execute_complaint_workflow(
    self,
    case_id: str,
    run_id: str,
    tenant_id: str,
    user_id: str,
) -> dict:
    """
    Execute the 13-node LangGraph complaint analysis workflow.

    Returns:
        {"run_id": str, "status": "draft_ready"|"review_required"|"failed"}
    """
    _setup_langsmith()
    logger.info("workflow.started", case_id=case_id, run_id=run_id)

    session = _get_sync_session()
    try:
        from sqlalchemy import update as sa_update
        from app.models.case import Case
        from app.models.workflow import WorkflowRun
        from packages.schemas.workflow_state import (
            ComplaintWorkflowState,
            WorkflowExecutionMetadata,
        )
        from packages.graph.nodes import ComplaintGraphRunner
        from packages.graph.graph import build_complaint_graph

        # ── 1. Load case (needed to populate complaint_text) ─────────────────
        case = session.get(Case, uuid.UUID(case_id))
        if case is None:
            raise ValueError(f"Case {case_id} not found")
        if str(case.tenant_id) != str(tenant_id):
            raise PermissionError(f"Cross-tenant access denied for case {case_id}")

        # ── 2. Mark WorkflowRun as running ────────────────────────────────────
        now = datetime.now(timezone.utc)
        session.execute(
            sa_update(WorkflowRun)
            .where(WorkflowRun.run_id == uuid.UUID(run_id))
            .values(status="running", started_at=now, current_node="load_case")
        )
        session.commit()

        # ── 3. Build initial state ────────────────────────────────────────────
        initial_state = ComplaintWorkflowState(
            case_id=case_id,
            tenant_id=tenant_id,
            user_id=user_id,
            complaint_text=case.complaint_text,
            complaint_channel=case.complaint_channel,
            product_area=case.product_area,
            case_metadata={
                "is_vulnerable_customer": case.is_vulnerable_customer,
                "is_hardship_related": case.is_hardship_related,
                "customer_ref": case.customer_ref,
                "priority": case.priority,
            },
            execution_metadata=WorkflowExecutionMetadata(
                run_id=run_id,
                started_at=now.isoformat(),
            ),
        )

        # ── 4. Build and execute graph ────────────────────────────────────────
        runner = ComplaintGraphRunner(
            session=session,
            run_id=run_id,
            tenant_id=tenant_id,
        )
        compiled = build_complaint_graph(runner)
        final_state = compiled.invoke(initial_state)

        # ── 5. Commit all node writes ─────────────────────────────────────────
        session.commit()

        # Extract final_status from returned state (may be dict or Pydantic model)
        if hasattr(final_state, "final_status"):
            final_status = final_state.final_status or "completed"
        elif isinstance(final_state, dict):
            final_status = final_state.get("final_status") or "completed"
        else:
            final_status = "completed"

        logger.info(
            "workflow.completed",
            case_id=case_id,
            run_id=run_id,
            final_status=final_status,
        )
        return {"run_id": run_id, "status": final_status}

    except Exception as exc:
        logger.exception(
            "workflow.failed", case_id=case_id, run_id=run_id, error=str(exc)
        )
        try:
            session.rollback()
            from sqlalchemy import update as sa_update
            from app.models.workflow import WorkflowRun

            session.execute(
                sa_update(WorkflowRun)
                .where(WorkflowRun.run_id == uuid.UUID(run_id))
                .values(
                    status="failed",
                    error_message=str(exc)[:2000],
                    completed_at=datetime.now(timezone.utc),
                )
            )
            session.commit()
        except Exception:
            logger.exception("workflow.failed_to_update_run", run_id=run_id)
        raise

    finally:
        session.close()
