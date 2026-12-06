"""Export requests persist operational work and delivery records atomically."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.export import ExportJob
from apps.api.app.models.runtime import RunEvent
from apps.api.app.models.security import AuditLog
from apps.api.app.services.audit_service import AuditService
from apps.api.app.services.export_service import ExportService
from packages.schemas.drafts import ExportFormat, ExportJobStatus
from tests.unit.approvals.conftest import ApprovalReadyDraft
from tests.unit.exports.test_export_eligibility import _approved_exportable_draft


async def _request(service, *, actor, draft: ApprovalReadyDraft, request_id):
    return await service.request(
        actor=actor,
        draft_version_id=draft.draft_version_id,
        format=ExportFormat.DOCX,
        client_request_id=request_id,
    )


@pytest.mark.asyncio
async def test_request_creates_job_outbox_audit_and_safe_sse_event_in_one_transaction(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    _, exporter = await _approved_exportable_draft(session, approval_ready_draft, actor_factory)

    reference = await _request(
        ExportService(session),
        actor=exporter,
        draft=approval_ready_draft,
        request_id=uuid4(),
    )

    job = await session.get(ExportJob, reference.export_job_id)
    outbox = await session.scalar(
        select(OutboxEvent).where(OutboxEvent.reference_id == reference.export_job_id)
    )
    audit = await session.scalar(
        select(AuditLog).where(
            AuditLog.object_type == "export_job",
            AuditLog.object_id == str(reference.export_job_id),
        )
    )
    event = await session.scalar(
        select(RunEvent).where(
            RunEvent.run_id == approval_ready_draft.run_id,
            RunEvent.event_type == "export_queued",
        )
    )
    assert reference.status is ExportJobStatus.PENDING
    assert reference.format is ExportFormat.DOCX
    assert job is not None and job.status == ExportJobStatus.PENDING.value
    assert job.draft_version_id == approval_ready_draft.draft_version_id
    assert outbox is not None
    assert outbox.event_type == "draft.export.requested"
    assert outbox.reference_type == "export_job"
    assert outbox.routing_key == "export_render"
    assert outbox.idempotency_key == f"draft.export.requested:{reference.export_job_id}:dispatch:1"
    assert audit is not None and audit.action == "draft.export.requested"
    assert event is not None and event.payload == {"export_job_id": str(reference.export_job_id)}


@pytest.mark.asyncio
async def test_client_request_replay_returns_the_existing_job_without_duplicate_delivery_records(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    _, exporter = await _approved_exportable_draft(session, approval_ready_draft, actor_factory)
    service = ExportService(session)
    request_id = uuid4()

    first = await _request(service, actor=exporter, draft=approval_ready_draft, request_id=request_id)
    replay = await _request(service, actor=exporter, draft=approval_ready_draft, request_id=request_id)

    assert replay == first
    assert await session.scalar(select(func.count()).select_from(ExportJob)) == 1
    assert await session.scalar(
        select(func.count()).select_from(OutboxEvent).where(
            OutboxEvent.reference_id == first.export_job_id
        )
    ) == 1
    assert await session.scalar(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "draft.export.requested"
        )
    ) == 1
    assert await session.scalar(
        select(func.count()).select_from(RunEvent).where(RunEvent.event_type == "export_queued")
    ) == 1


@pytest.mark.asyncio
async def test_request_rolls_back_job_outbox_audit_and_event_when_audit_write_fails(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory, monkeypatch
) -> None:
    _, exporter = await _approved_exportable_draft(session, approval_ready_draft, actor_factory)

    async def fail_audit(self, event):
        del self, event
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(AuditService, "record", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        await _request(
            ExportService(session),
            actor=exporter,
            draft=approval_ready_draft,
            request_id=uuid4(),
        )

    assert await session.scalar(select(func.count()).select_from(ExportJob)) == 0
    assert await session.scalar(
        select(func.count()).select_from(OutboxEvent).where(
            OutboxEvent.event_type == "draft.export.requested"
        )
    ) == 0
    assert await session.scalar(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "draft.export.requested"
        )
    ) == 0
    assert await session.scalar(
        select(func.count()).select_from(RunEvent).where(RunEvent.event_type == "export_queued")
    ) == 0
