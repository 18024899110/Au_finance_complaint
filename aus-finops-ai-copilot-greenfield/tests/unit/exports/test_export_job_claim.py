"""Export Worker claims are lease-guarded and recheck durable eligibility."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.export import ExportJob
from apps.api.app.repositories.export_repository import ExportRepository
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.draft_invalidation_service import DraftInvalidationService
from apps.api.app.services.export_service import ExportService
from packages.schemas.drafts import ExportFormat, ExportJobStatus
from tests.unit.approvals.test_approval_invalidation import _system_actor
from tests.unit.exports.test_export_eligibility import _approved_exportable_draft


def _worker(tenant_id):
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.SERVICE_ACCOUNT,
        user_id=None,
        tenant_id=tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="export-worker-test",
    )


@pytest.mark.asyncio
async def test_only_one_worker_claims_a_durable_job_and_owns_the_lease(
    session: AsyncSession, approval_ready_draft, actor_factory
) -> None:
    _, exporter = await _approved_exportable_draft(session, approval_ready_draft, actor_factory)
    job = await ExportService(session).request(
        actor=exporter,
        draft_version_id=approval_ready_draft.draft_version_id,
        format=ExportFormat.DOCX,
        client_request_id=uuid4(),
    )
    worker = _worker(approval_ready_draft.tenant_id)
    now = datetime.now(UTC)
    claimed = await ExportService(session).claim(
        worker=worker,
        export_job_id=job.export_job_id,
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=5),
    )
    duplicate = await ExportService(session).claim(
        worker=worker,
        export_job_id=job.export_job_id,
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=5),
    )

    stored = await session.get(ExportJob, job.export_job_id)
    assert claimed is not None and claimed.attempt_no == 1
    assert duplicate is None
    assert stored is not None and stored.status == ExportJobStatus.PROCESSING.value
    assert stored.lease_owner == str(worker.actor_id)


@pytest.mark.asyncio
async def test_heartbeat_requires_the_current_lease_token_and_version(
    session: AsyncSession, approval_ready_draft, actor_factory
) -> None:
    _, exporter = await _approved_exportable_draft(session, approval_ready_draft, actor_factory)
    reference = await ExportService(session).request(
        actor=exporter,
        draft_version_id=approval_ready_draft.draft_version_id,
        format=ExportFormat.PDF,
        client_request_id=uuid4(),
    )
    worker = _worker(approval_ready_draft.tenant_id)
    token = uuid4()
    now = datetime.now(UTC)
    claimed = await ExportService(session).claim(
        worker=worker,
        export_job_id=reference.export_job_id,
        lease_token=token,
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    assert claimed is not None
    job = await session.get(ExportJob, reference.export_job_id)
    assert job is not None
    expected_version = job.version
    repository = ExportRepository(session)

    rejected = await repository.heartbeat(
        tenant_id=job.tenant_id,
        export_job_id=job.export_job_id,
        worker_id=str(worker.actor_id),
        lease_token=uuid4(),
        expected_version=expected_version,
        now=now,
        lease_until=now + timedelta(minutes=2),
    )
    refreshed = await repository.heartbeat(
        tenant_id=job.tenant_id,
        export_job_id=job.export_job_id,
        worker_id=str(worker.actor_id),
        lease_token=token,
        expected_version=expected_version,
        now=now,
        lease_until=now + timedelta(minutes=2),
    )

    assert rejected is None
    assert refreshed is not None and refreshed.version == expected_version + 1


@pytest.mark.asyncio
async def test_watchdog_requeues_an_expired_lease_with_the_same_job_id(
    session: AsyncSession, approval_ready_draft, actor_factory
) -> None:
    _, exporter = await _approved_exportable_draft(session, approval_ready_draft, actor_factory)
    reference = await ExportService(session).request(
        actor=exporter,
        draft_version_id=approval_ready_draft.draft_version_id,
        format=ExportFormat.DOCX,
        client_request_id=uuid4(),
    )
    worker = _worker(approval_ready_draft.tenant_id)
    now = datetime.now(UTC)
    assert await ExportService(session).claim(
        worker=worker,
        export_job_id=reference.export_job_id,
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    await session.execute(
        update(ExportJob)
        .where(ExportJob.export_job_id == reference.export_job_id)
        .values(lease_expires_at=now - timedelta(seconds=1))
    )
    await session.commit()

    repository = ExportRepository(session)
    assert await repository.list_expired(now=now, batch_size=10) == (reference.export_job_id,)
    assert await repository.recover_expired(
        export_job_id=reference.export_job_id,
        watchdog_id="export-watchdog",
        now=now,
        max_attempts=2,
    )

    stored = await session.get(ExportJob, reference.export_job_id)
    retry = await session.scalar(
        select(OutboxEvent).where(
            OutboxEvent.reference_id == reference.export_job_id,
            OutboxEvent.event_type == "draft.export.retry.requested",
        )
    )
    assert stored is not None and stored.status == ExportJobStatus.RETRY_PENDING.value
    assert retry is not None and retry.reference_id == reference.export_job_id


@pytest.mark.asyncio
async def test_worker_blocks_a_job_when_approval_is_invalidated_before_render(
    session: AsyncSession, approval_ready_draft, actor_factory
) -> None:
    _, exporter = await _approved_exportable_draft(session, approval_ready_draft, actor_factory)
    reference = await ExportService(session).request(
        actor=exporter,
        draft_version_id=approval_ready_draft.draft_version_id,
        format=ExportFormat.PDF,
        client_request_id=uuid4(),
    )
    await DraftInvalidationService(session).invalidate_for_dependency_change(
        actor=_system_actor(approval_ready_draft.tenant_id),
        dependency_type="case_ai_version",
        dependency_id=approval_ready_draft.case_id,
        dependency_version=2,
        reason_code="case_ai_input_changed",
        operation_id=uuid4(),
    )
    now = datetime.now(UTC)
    claimed = await ExportService(session).claim(
        worker=_worker(approval_ready_draft.tenant_id),
        export_job_id=reference.export_job_id,
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=1),
    )

    stored = await session.get(ExportJob, reference.export_job_id)
    assert claimed is None
    assert stored is not None and stored.status == ExportJobStatus.BLOCKED.value
    assert stored.error_code == "export_eligibility_lost"
