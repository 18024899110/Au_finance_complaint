"""
Audit log repository — append-only, no updates or deletes.
"""
import uuid

from sqlalchemy import and_, desc, select

from app.models.audit import AuditLog
from app.repositories.base import BaseRepository
from app.security.types import ActorType


class AuditRepository(BaseRepository[AuditLog]):
    model = AuditLog

    async def append(
        self,
        tenant_id: uuid.UUID,
        action: str,
        object_type: str,
        object_id: str,
        actor_id: uuid.UUID | None = None,
        actor_role: str | None = None,
        actor_type: ActorType = ActorType.SYSTEM,
        actor_membership_id: uuid.UUID | None = None,
        actor_roles: list[str] | None = None,
        request_id: uuid.UUID | None = None,
        event_version: int = 1,
        data_classification: str = "operational",
        before_summary: dict[str, object] | None = None,
        after_summary: dict[str, object] | None = None,
        metadata: dict[str, object] | None = None,
        correlation_id: str | None = None,
    ) -> AuditLog:
        """The only write operation allowed on audit_logs."""
        log = AuditLog(
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            actor_type=actor_type.value,
            actor_membership_id=actor_membership_id,
            actor_roles=actor_roles or [],
            request_id=request_id,
            event_version=event_version,
            data_classification=data_classification,
            action=action,
            object_type=object_type,
            object_id=str(object_id),
            before_summary=before_summary,
            after_summary=after_summary,
            metadata_=metadata or {},
            correlation_id=correlation_id,
        )
        self.session.add(log)
        await self.session.flush()
        return log

    async def list_by_tenant(
        self,
        tenant_id: uuid.UUID,
        object_type: str | None = None,
        actor_id: uuid.UUID | None = None,
        action: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[AuditLog], int]:
        filters = [AuditLog.tenant_id == tenant_id]
        if object_type:
            filters.append(AuditLog.object_type == object_type)
        if actor_id:
            filters.append(AuditLog.actor_id == actor_id)
        if action:
            filters.append(AuditLog.action == action)

        stmt = (
            select(AuditLog)
            .where(and_(*filters))
            .order_by(desc(AuditLog.occurred_at))
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        logs = list(result.scalars().all())
        total = await self.count(*filters)
        return logs, total
