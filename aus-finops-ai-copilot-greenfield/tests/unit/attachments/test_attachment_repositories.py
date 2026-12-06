from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import AttachmentProcessingJob, CaseAttachment
from apps.api.app.models.conversation import Case, OutboxEvent
from apps.api.app.models.security import Tenant
from apps.api.app.repositories.attachment_repository import (
    AttachmentRepository,
    ProcessingJobRepository,
)
from packages.schemas.attachment_types import ClaimedProcessingJob, ProcessingStage


def test_attachment_repository_has_an_explicit_tenant_scoped_contract() -> None:
    assert CaseAttachment.__tablename__ == "case_attachments"
    assert callable(AttachmentRepository.get_for_update)
    assert callable(AttachmentRepository.list_active)
    assert callable(AttachmentRepository.lock_case_attachment_budget)


@pytest.mark.asyncio
async def test_attachment_repository_never_returns_another_tenant() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tenant_id, other_tenant_id, case_id = uuid4(), uuid4(), uuid4()
    attachment = CaseAttachment(
        tenant_id=tenant_id,
        case_id=case_id,
        source_id=uuid4(),
        client_request_id="request-a",
        authoritative_bytes=123,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    try:
        async with factory() as session:
            tenant = Tenant(tenant_id=tenant_id)
            case = Case(case_id=case_id, tenant_id=tenant_id)
            session.add_all((tenant, case))
            await session.flush()
            session.add(attachment)
            await session.commit()
            repository = AttachmentRepository(session)
            assert await repository.get_for_update(
                tenant_id=other_tenant_id, case_id=case_id, attachment_id=attachment.attachment_id
            ) is None
            budget = await repository.lock_case_attachment_budget(
                tenant_id=tenant_id, case_id=case_id
            )
            assert budget.attachment_count == 1
            assert budget.total_bytes == 123
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_processing_job_completion_is_bound_to_the_current_lease() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    job = AttachmentProcessingJob(
        tenant_id=uuid4(),
        case_id=uuid4(),
        attachment_id=uuid4(),
        source_id=uuid4(),
        source_version_id=uuid4(),
        current_stage=ProcessingStage.MALWARE_SCAN.value,
        available_at=now,
    )
    try:
        async with factory() as session:
            session.add(job)
            await session.commit()
            repository = ProcessingJobRepository(session)
            claimed = await repository.claim(
                processing_job_id=job.processing_job_id,
                worker_id="worker-a",
                lease_token=uuid4(),
                now=now,
                lease_until=now.replace(year=now.year + 1),
            )
            assert isinstance(claimed, ClaimedProcessingJob)
            assert await repository.complete(
                processing_job_id=claimed.processing_job_id,
                lease_owner=claimed.lease_owner,
                lease_token=claimed.lease_token,
                expected_version=claimed.version,
                now=now,
            )
            assert not await repository.complete(
                processing_job_id=claimed.processing_job_id,
                lease_owner=claimed.lease_owner,
                lease_token=claimed.lease_token,
                expected_version=claimed.version,
                now=now,
            )
            await session.commit()
            await session.refresh(job)
            assert job.status == "completed"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_expired_job_recovery_writes_a_retry_outbox_event_atomically() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    job = AttachmentProcessingJob(
        tenant_id=uuid4(),
        case_id=uuid4(),
        attachment_id=uuid4(),
        source_id=uuid4(),
        source_version_id=uuid4(),
        current_stage=ProcessingStage.MALWARE_SCAN.value,
        status="processing",
        lease_owner="crashed-worker",
        lease_token=uuid4(),
        lease_expires_at=now - timedelta(minutes=1),
        available_at=now - timedelta(minutes=1),
    )
    try:
        async with factory() as session:
            session.add(job)
            await session.commit()
            repository = ProcessingJobRepository(session)
            assert await repository.list_expired_retryable(now=now, batch_size=10) == (job.processing_job_id,)
            assert await repository.recover_expired(
                processing_job_id=job.processing_job_id,
                worker_id="watchdog",
                now=now,
            )
            await session.commit()
            await session.refresh(job)
            event = await session.get(
                OutboxEvent,
                (await session.scalars(
                    OutboxEvent.__table__.select()
                    .with_only_columns(OutboxEvent.outbox_event_id)
                    .where(OutboxEvent.reference_id == job.processing_job_id)
                )).first(),
            )
            assert job.status == "retry_pending"
            assert event is not None
            assert event.event_type == "attachment.processing.retry.requested"
    finally:
        await engine.dispose()
