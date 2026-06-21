"""
Workflow router — LangGraph run management.

Exposes:
- Run status polling
- Run step / trace inspection
- Manual workflow continuation after human review
- Run history for a case

Note: workflow *triggering* is done via POST /cases/{id}/run-workflow.
This router handles run lifecycle management.
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies import get_current_user, get_workflow_service
from app.schemas.workflow import WorkflowRunResponse, WorkflowStepResponse
from app.services.workflow_service import WorkflowService

router = APIRouter(prefix="/workflow")


@router.get(
    "/runs/{run_id}",
    response_model=WorkflowRunResponse,
    summary="Get workflow run status and summary",
)
async def get_run(
    run_id: uuid.UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    workflow_svc: Annotated[WorkflowService, Depends(get_workflow_service)],
) -> WorkflowRunResponse:
    """
    Returns current status, step progress, and output summary for a workflow run.
    Includes LangSmith trace URL if tracing is enabled.
    """
    run = await workflow_svc.get_run(
        run_id=run_id,
        tenant_id=current_user["tenant_id"],
    )
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow run {run_id} not found",
        )
    return run


@router.get(
    "/runs/{run_id}/steps",
    response_model=list[WorkflowStepResponse],
    summary="Get workflow run step trace",
)
async def get_run_steps(
    run_id: uuid.UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    workflow_svc: Annotated[WorkflowService, Depends(get_workflow_service)],
) -> list[WorkflowStepResponse]:
    """
    Returns ordered list of executed workflow nodes with inputs, outputs,
    and tool calls for each step.
    Used by the Audit / Run Trace View in the frontend.
    """
    return await workflow_svc.get_run_steps(
        run_id=run_id,
        tenant_id=current_user["tenant_id"],
    )


@router.get(
    "/cases/{case_id}/runs",
    response_model=list[WorkflowRunResponse],
    summary="List workflow runs for a case",
)
async def list_case_runs(
    case_id: uuid.UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    workflow_svc: Annotated[WorkflowService, Depends(get_workflow_service)],
) -> list[WorkflowRunResponse]:
    return await workflow_svc.list_runs_for_case(
        case_id=case_id,
        tenant_id=current_user["tenant_id"],
    )


@router.post(
    "/runs/{run_id}/continue",
    response_model=WorkflowRunResponse,
    summary="Continue a paused workflow after human review",
)
async def continue_run(
    run_id: uuid.UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    workflow_svc: Annotated[WorkflowService, Depends(get_workflow_service)],
) -> WorkflowRunResponse:
    """
    Resume a workflow that was interrupted for human review.
    Only callable by users with REVIEWER or ADMIN role.
    The review decision must be recorded before calling this endpoint.
    """
    if current_user.get("role") not in ("reviewer", "admin", "compliance_lead"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to continue workflow",
        )
    return await workflow_svc.continue_run(
        run_id=run_id,
        tenant_id=current_user["tenant_id"],
        actor_id=current_user["user_id"],
    )
