"""
Case service — complaint case business logic.

Orchestrates: case repository, event recording, audit logging, workflow triggering.
Does NOT own: authorization (router layer), workflow execution (workflow_service).
"""
import math
import uuid
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.case import Case, CaseEvent
from app.repositories.case_repository import CaseRepository, CaseEventRepository
from app.repositories.audit_repository import AuditRepository
from app.schemas.cases import (
    CaseCreateRequest, CaseUpdateRequest,
    CaseResponse, CaseListResponse, CaseEventResponse, CaseSummaryResponse,
    CaseClassification, RiskFlag,
)

logger = structlog.get_logger(__name__)


class CaseService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.case_repo = CaseRepository(session)
        self.event_repo = CaseEventRepository(session)
        self.audit_repo = AuditRepository(session)

    async def create_case(
        self,
        payload: CaseCreateRequest,
        operator_id: str,
        tenant_id: str,
    ) -> CaseResponse:
        op_uuid = uuid.UUID(operator_id)
        tenant_uuid = uuid.UUID(tenant_id)

        case = await self.case_repo.create(
            tenant_id=tenant_uuid,
            complaint_text=payload.complaint_text,
            complaint_channel=payload.complaint_channel,
            product_area=payload.product_area,
            priority=payload.priority,
            customer_ref=payload.customer_ref,
            is_vulnerable_customer=payload.is_vulnerable_customer,
            is_hardship_related=payload.is_hardship_related,
            metadata_=payload.metadata,
            created_by=op_uuid,
            status="open",
        )

        # Record intake event on timeline
        await self.case_repo._append_event(
            case_id=case.case_id,
            event_type="case.created",
            actor_id=op_uuid,
            payload={
                "complaint_channel": payload.complaint_channel,
                "product_area": payload.product_area,
                "priority": payload.priority,
                "is_vulnerable_customer": payload.is_vulnerable_customer,
                "is_hardship_related": payload.is_hardship_related,
            },
        )

        # Immutable audit record
        await self.audit_repo.append(
            tenant_id=tenant_uuid,
            actor_id=op_uuid,
            actor_role="operator",
            action="case.created",
            object_type="case",
            object_id=str(case.case_id),
            after_summary={
                "status": "open",
                "priority": payload.priority,
                "product_area": payload.product_area,
            },
        )

        logger.info("case_created", case_id=str(case.case_id), tenant_id=tenant_id)
        return self._to_response(case)

    async def list_cases(
        self,
        tenant_id: str,
        status_filter: str | None,
        priority: str | None,
        product_area: str | None,
        assigned_to: uuid.UUID | None,
        page: int,
        page_size: int,
    ) -> CaseListResponse:
        tenant_uuid = uuid.UUID(tenant_id)
        offset = (page - 1) * page_size

        cases, total = await self.case_repo.list_by_tenant(
            tenant_id=tenant_uuid,
            status=status_filter,
            priority=priority,
            product_area=product_area,
            assigned_to=assigned_to,
            offset=offset,
            limit=page_size,
        )

        return CaseListResponse(
            items=[self._to_response(c) for c in cases],
            total=total,
            page=page,
            page_size=page_size,
            pages=math.ceil(total / page_size) if total else 0,
        )

    async def get_case(
        self, case_id: uuid.UUID, tenant_id: str
    ) -> CaseResponse | None:
        tenant_uuid = uuid.UUID(tenant_id)
        case = await self.case_repo.get_by_id_and_tenant(case_id, tenant_uuid)
        if case is None:
            return None
        return self._to_response(case)

    async def update_case(
        self,
        case_id: uuid.UUID,
        tenant_id: str,
        payload: CaseUpdateRequest,
        actor_id: str,
    ) -> CaseResponse | None:
        tenant_uuid = uuid.UUID(tenant_id)
        actor_uuid = uuid.UUID(actor_id)

        case = await self.case_repo.get_by_id_and_tenant(case_id, tenant_uuid)
        if case is None:
            return None

        before = {
            "priority": case.priority,
            "product_area": case.product_area,
            "assigned_to": str(case.assigned_to) if case.assigned_to else None,
        }

        update_fields: dict[str, Any] = {}
        if payload.priority is not None:
            update_fields["priority"] = payload.priority
        if payload.product_area is not None:
            update_fields["product_area"] = payload.product_area
        if payload.assigned_to is not None:
            update_fields["assigned_to"] = payload.assigned_to
        if payload.is_vulnerable_customer is not None:
            update_fields["is_vulnerable_customer"] = payload.is_vulnerable_customer
        if payload.is_hardship_related is not None:
            update_fields["is_hardship_related"] = payload.is_hardship_related
        if payload.metadata is not None:
            update_fields["metadata_"] = payload.metadata

        for field, value in update_fields.items():
            setattr(case, field, value)
        case = await self.case_repo.save(case)

        await self.case_repo._append_event(
            case_id=case_id,
            event_type="case.updated",
            actor_id=actor_uuid,
            payload={"changes": update_fields},
        )
        await self.audit_repo.append(
            tenant_id=tenant_uuid,
            actor_id=actor_uuid,
            action="case.updated",
            object_type="case",
            object_id=str(case_id),
            before_summary=before,
            after_summary={k.rstrip("_"): str(v) for k, v in update_fields.items()},
        )

        return self._to_response(case)

    async def get_case_events(
        self, case_id: uuid.UUID, tenant_id: str
    ) -> list[CaseEventResponse]:
        # Verify tenant access
        case = await self.case_repo.get_by_id_and_tenant(case_id, uuid.UUID(tenant_id))
        if case is None:
            return []
        events = await self.event_repo.list_for_case(case_id)
        return [self._event_to_response(e) for e in events]

    async def trigger_workflow(
        self,
        case_id: uuid.UUID,
        tenant_id: str,
        actor_id: str,
    ) -> CaseSummaryResponse:
    
        from app.repositories.workflow_repository import WorkflowRunRepository
        tenant_uuid = uuid.UUID(tenant_id)
        actor_uuid = uuid.UUID(actor_id)
        # 这里只是转换类型，然后传给workflow_repository.py中的create方法

        # Verify case exists and belongs to tenant
        case = await self.case_repo.get_by_id_and_tenant(case_id, tenant_uuid)
        if case is None:
            from fastapi import HTTPException, status
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail=f"Case {case_id} not found")
        previous_status = case.status

        # Create run record
        run_repo = WorkflowRunRepository(self.session)
        run = await run_repo.create(
            case_id=case_id,
            tenant_id=tenant_uuid,
            triggered_by=actor_uuid,
            status="queued",
        )

        # Update case to point to current run
        case.current_run_id = run.run_id
        case.status = "in_triage"
        await self.case_repo.save(case)

        await self.case_repo._append_event(
            case_id=case_id,
            event_type="workflow.triggered",
            actor_id=actor_uuid,
            payload={"run_id": str(run.run_id)},
        )

        # Enqueue Celery task via send_task (no worker import needed in API)
        try:
            from app.celery_client import celery_client
            celery_client.send_task(
                "worker.tasks.workflow.execute_complaint_workflow",
                kwargs={
                    "case_id": str(case_id),
                    "run_id": str(run.run_id),
                    "tenant_id": tenant_id,
                    "user_id": actor_id,
                },
                queue="workflow",
            )
        except Exception as exc:
            await run_repo.update_status(
                run_id=run.run_id,
                status="failed",
                error_message=str(exc),
            )
            case.status = previous_status
            case.current_run_id = None
            await self.case_repo.save(case)
            logger.warning("celery_enqueue_failed",
                           run_id=str(run.run_id),
                           error=str(exc))
            from fastapi import HTTPException, status
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Workflow queue is unavailable. Please retry shortly.",
            ) from exc

        logger.info("workflow_triggered", case_id=str(case_id), run_id=str(run.run_id))
        return CaseSummaryResponse(case_id=case_id, run_id=run.run_id)

    # ── Private helpers ────────────────────────────────────────────────────────

    def _to_response(self, case: Case) -> CaseResponse:
        classification = None
        if case.classification_category:
            risk_flags = [
                RiskFlag(**f) for f in (case.risk_flags or [])
            ]
            classification = CaseClassification(
                category=case.classification_category,
                product_area=case.product_area,
                confidence=float(case.classification_confidence or 0),
                risk_score=float(case.risk_score or 0),
                requires_review=case.review_required,
                risk_flags=risk_flags,
            )

        return CaseResponse(
            case_id=case.case_id,
            tenant_id=case.tenant_id,
            complaint_text=case.complaint_text,
            complaint_channel=case.complaint_channel,
            product_area=case.product_area,
            status=case.status,
            priority=case.priority,
            is_vulnerable_customer=case.is_vulnerable_customer,
            is_hardship_related=case.is_hardship_related,
            customer_ref=case.customer_ref,
            classification=classification,
            created_at=case.created_at,
            updated_at=case.updated_at,
            created_by=case.created_by,
            assigned_to=case.assigned_to,
            current_run_id=case.current_run_id,
            metadata=case.metadata_ or {},
        )

    def _event_to_response(self, event: CaseEvent) -> CaseEventResponse:
        return CaseEventResponse(
            event_id=event.event_id,
            case_id=event.case_id,
            event_type=event.event_type,
            actor_id=event.actor_id,
            payload=event.payload,
            occurred_at=event.occurred_at,
        )
