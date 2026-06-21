"""
Audit service — append-only audit log management.

The audit log is immutable by design: no updates or deletes.
All significant system actions (case state changes, workflow decisions,
review actions, document ingestion) MUST produce an audit record.

Satisfies AFCA record-keeping and internal compliance requirements
for AI-assisted complaint handling under AS/NZS ISO 31000 and
ASIC RG 271 obligations.
"""
import math
import uuid

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog
from app.repositories.audit_repository import AuditRepository
from app.schemas.audit import AuditLogResponse, AuditLogListResponse

logger = structlog.get_logger(__name__)


class AuditService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.audit_repo = AuditRepository(session)

    async def record(
        self,
        tenant_id: str,
        action: str,
        object_type: str,
        object_id: str,
        actor_id: str | None = None,
        actor_role: str | None = None,
        before: dict | None = None,
        after: dict | None = None,
        metadata: dict | None = None,
        correlation_id: str | None = None,
    ) -> AuditLog:
        """
        Persist an immutable audit event. This is the ONLY write path to audit_logs.

        Called by all other services on significant state changes.
        The actor_id should be the authenticated user; pass None for system-initiated events.
        """
        actor_uuid = uuid.UUID(actor_id) if actor_id else None
        tenant_uuid = uuid.UUID(tenant_id)

        log = await self.audit_repo.append(
            tenant_id=tenant_uuid,
            actor_id=actor_uuid,
            actor_role=actor_role,
            action=action,
            object_type=object_type,
            object_id=object_id,
            before_summary=before,
            after_summary=after,
            metadata=metadata,
            correlation_id=correlation_id,
        )

        logger.info(
            "audit_event_recorded",
            action=action,
            object_type=object_type,
            object_id=object_id,
            actor_id=actor_id,
            tenant_id=tenant_id,
        )
        return log

    async def list_logs(
        self,
        tenant_id: str,
        object_type: str | None = None,
        actor_id: str | uuid.UUID | None = None,
        action: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> AuditLogListResponse:
        """Paginated audit log query — admin and compliance_lead only."""
        tenant_uuid = uuid.UUID(tenant_id)
        actor_uuid = uuid.UUID(str(actor_id)) if actor_id else None
        offset = (page - 1) * page_size

        logs, total = await self.audit_repo.list_by_tenant(
            tenant_id=tenant_uuid,
            object_type=object_type,
            actor_id=actor_uuid,
            action=action,
            offset=offset,
            limit=page_size,
        )

        return AuditLogListResponse(
            items=[self._to_response(log) for log in logs],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_log(
        self, log_id: uuid.UUID, tenant_id: str
    ) -> AuditLogResponse | None:
        """Fetch a single audit log entry — tenant-scoped."""
        log = await self.audit_repo.get_by_id(log_id)
        if log is None or str(log.tenant_id) != tenant_id:
            return None
        return self._to_response(log)

    # ── Private helpers ────────────────────────────────────────────────────────

    def _to_response(self, log: AuditLog) -> AuditLogResponse:
        return AuditLogResponse(
            log_id=log.log_id,
            tenant_id=log.tenant_id,
            actor_id=log.actor_id,
            action=log.action,
            object_type=log.object_type,
            object_id=log.object_id,
            before_summary=log.before_summary,
            after_summary=log.after_summary,
            metadata=log.metadata_ or {},
            occurred_at=log.occurred_at,
        )
