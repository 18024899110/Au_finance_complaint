"""
Review task repository.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, and_, desc, update as sa_update

from app.models.review import ReviewTask
from app.repositories.base import BaseRepository


class ReviewRepository(BaseRepository[ReviewTask]):
    model = ReviewTask

    async def get_by_id_and_tenant(
        self, task_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> ReviewTask | None:
        stmt = select(ReviewTask).where(
            ReviewTask.task_id == task_id,
            ReviewTask.tenant_id == tenant_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_pending(
        self, tenant_id: uuid.UUID, offset: int = 0, limit: int = 50
    ) -> tuple[list[ReviewTask], int]:
        """Return pending review tasks sorted by created_at (oldest first = SLA priority)."""
        filters = [
            ReviewTask.tenant_id == tenant_id,
            ReviewTask.status == "pending",
        ]
        stmt = (
            select(ReviewTask)
            .where(and_(*filters))
            .order_by(ReviewTask.created_at)     # oldest first = highest SLA risk
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        tasks = list(result.scalars().all())
        total = await self.count(*filters)
        return tasks, total

    async def record_action(
        self,
        task: ReviewTask,
        action: str,
        reviewer_id: uuid.UUID,
        comment: str | None = None,
        edited_draft: str | None = None,
    ) -> ReviewTask:
        task.action = action
        task.reviewer_id = reviewer_id
        task.comment = comment
        task.edited_draft = edited_draft
        task.actioned_at = datetime.now(timezone.utc)
        task.status = "completed" if action != "escalate" else "escalated"
        await self.session.flush()
        return task
