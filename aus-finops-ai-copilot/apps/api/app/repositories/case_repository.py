"""
Case repository — all database operations for cases and case events.
Never contains business logic — only query construction.
"""
import uuid
from typing import Any

from sqlalchemy import select, and_, desc
from sqlalchemy.orm import selectinload

from app.models.case import Case, CaseEvent
from app.repositories.base import BaseRepository


class CaseRepository(BaseRepository[Case]):
    model = Case

    async def get_by_id_and_tenant(
        self, case_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Case | None:
        """Tenant-scoped case lookup — returns None for cross-tenant access."""
        stmt = (
            select(Case)
            .where(Case.case_id == case_id, Case.tenant_id == tenant_id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_tenant(
        self,
        tenant_id: uuid.UUID,
        status: str | None = None,
        priority: str | None = None,
        product_area: str | None = None,
        assigned_to: uuid.UUID | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> tuple[list[Case], int]:
        """Return (cases, total_count) for pagination."""
        filters = [Case.tenant_id == tenant_id]
        if status:
            filters.append(Case.status == status)
        if priority:
            filters.append(Case.priority == priority)
        if product_area:
            filters.append(Case.product_area == product_area)
        if assigned_to:
            filters.append(Case.assigned_to == assigned_to)

        stmt = (
            select(Case)
            .where(and_(*filters))
            .order_by(desc(Case.created_at))
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        cases = list(result.scalars().all())
        total = await self.count(*filters)
        return cases, total

    async def get_with_events(
        self, case_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Case | None:
        """Load case with events eagerly (avoids N+1 on event timeline)."""
        stmt = (
            select(Case)
            .options(selectinload(Case.events))
            .where(Case.case_id == case_id, Case.tenant_id == tenant_id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def update_status(
        self,
        case: Case,
        new_status: str,
        actor_id: uuid.UUID,
    ) -> Case:
        """Update case status and emit a CASE_STATUS_CHANGED event."""
        old_status = case.status
        case.status = new_status
        await self.session.flush()
        # Emit timeline event
        await self._append_event(
            case_id=case.case_id,
            event_type="case.status_changed",
            actor_id=actor_id,
            payload={"from": old_status, "to": new_status},
        )
        return case

    async def write_ai_classification(
        self,
        case: Case,
        classification: dict[str, Any],
    ) -> Case:
        """Write back AI classification results from the workflow."""
        case.classification_category = classification.get("category")
        case.classification_confidence = classification.get("confidence")
        case.risk_score = classification.get("risk_score")
        case.risk_flags = classification.get("risk_flags", [])
        case.review_required = classification.get("requires_review", False)
        await self.session.flush()
        return case

    async def _append_event(
        self,
        case_id: uuid.UUID,
        event_type: str,
        actor_id: uuid.UUID | None,
        payload: dict[str, Any],
    ) -> CaseEvent:
        event = CaseEvent(
            case_id=case_id,
            event_type=event_type,
            actor_id=actor_id,
            payload=payload,
        )
        self.session.add(event)
        await self.session.flush()
        return event


class CaseEventRepository(BaseRepository[CaseEvent]):
    model = CaseEvent

    async def list_for_case(self, case_id: uuid.UUID) -> list[CaseEvent]:
        stmt = (
            select(CaseEvent)
            .where(CaseEvent.case_id == case_id)
            .order_by(CaseEvent.occurred_at)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
