"""
Workflow run and step repositories.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, and_, desc, update as sa_update

from app.models.workflow import WorkflowRun, WorkflowStep
from app.repositories.base import BaseRepository


class WorkflowRunRepository(BaseRepository[WorkflowRun]):
    model = WorkflowRun

    async def get_by_id_and_tenant(
        self, run_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> WorkflowRun | None:
        stmt = select(WorkflowRun).where(
            WorkflowRun.run_id == run_id,
            WorkflowRun.tenant_id == tenant_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_case(
        self, case_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> list[WorkflowRun]:
        stmt = (
            select(WorkflowRun)
            .where(WorkflowRun.case_id == case_id, WorkflowRun.tenant_id == tenant_id)
            .order_by(desc(WorkflowRun.created_at))
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def update_status(
        self,
        run_id: uuid.UUID,
        status: str,
        current_node: str | None = None,
        error_message: str | None = None,
    ) -> None:
        values: dict = {"status": status}
        if current_node is not None:
            values["current_node"] = current_node
        if error_message is not None:
            values["error_message"] = error_message
        if status == "running" and not values.get("started_at"):
            values["started_at"] = datetime.now(timezone.utc)
        if status in ("completed", "failed", "cancelled"):
            values["completed_at"] = datetime.now(timezone.utc)

        stmt = sa_update(WorkflowRun).where(WorkflowRun.run_id == run_id).values(**values)
        await self.session.execute(stmt)

    async def persist_state_snapshot(
        self, run_id: uuid.UUID, state: dict
    ) -> None:
        stmt = (
            sa_update(WorkflowRun)
            .where(WorkflowRun.run_id == run_id)
            .values(state_snapshot=state)
        )
        await self.session.execute(stmt)


class WorkflowStepRepository(BaseRepository[WorkflowStep]):
    model = WorkflowStep

    async def list_for_run(self, run_id: uuid.UUID) -> list[WorkflowStep]:
        stmt = (
            select(WorkflowStep)
            .where(WorkflowStep.run_id == run_id)
            .order_by(WorkflowStep.step_order)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
