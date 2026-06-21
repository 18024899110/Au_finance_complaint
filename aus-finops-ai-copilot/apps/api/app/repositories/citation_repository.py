"""
Citation repository — read access to citation records created by the workflow.

Citations are written by the LangGraph finalise node (worker/tasks/workflow.py).
This repository provides read-only access for the API layer.
"""
import uuid

from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.citation import Citation
from app.repositories.base import BaseRepository


class CitationRepository(BaseRepository[Citation]):
    model = Citation

    async def list_for_case(
        self,
        case_id: uuid.UUID,
        tenant_id: uuid.UUID,
        draft_id: uuid.UUID | None = None,
    ) -> list[Citation]:
        """
        Return citations for a case, optionally filtered by draft_id.

        Tenant isolation is enforced by joining through the case_id FK —
        the caller must have already verified the case belongs to tenant_id
        before calling this method.
        """
        from app.models.case import Case

        # Subquery: verify case belongs to tenant
        case_subq = (
            select(Case.case_id)
            .where(Case.case_id == case_id, Case.tenant_id == tenant_id)
            .scalar_subquery()
        )

        filters = [Citation.case_id == case_subq]
        if draft_id is not None:
            filters.append(Citation.draft_id == draft_id)

        stmt = (
            select(Citation)
            .where(and_(*filters))
            .order_by(Citation.created_at)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_for_run(self, run_id: uuid.UUID) -> list[Citation]:
        """Return all citations produced by a specific workflow run."""
        stmt = (
            select(Citation)
            .where(Citation.run_id == run_id)
            .order_by(Citation.created_at)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
