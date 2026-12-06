import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, inspect, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from apps.api.app.models.attachment import (
    AttachmentProcessingAttempt,
    AttachmentProcessingJob,
    AttachmentQuarantineReview,
    AttachmentSafetyFinding,
    AttachmentUploadReservation,
    CaseAttachment,
    SourceChunk,
    SourceChunkRelation,
    SourcePage,
)
from apps.api.app.models.conversation import Case, OutboxEvent
from apps.api.app.models.evidence import (
    DraftCitation,
    EvidenceEvent,
    EvidenceItem,
    EvidenceRelation,
    EvidenceSource,
    EvidenceSourceVersion,
)
from apps.api.app.models.search_index import (
    SearchIndexJob,
    SearchIndexJobAttempt,
    SearchIndexVerification,
    SourceIndexManifest,
)
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.attachment_repository import (
    ProcessingClaimRejected,
    ProcessingJobRepository,
)
from apps.api.app.repositories.search_index_job_repository import SearchIndexJobRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import HumanRole, ResourceType
from apps.api.app.services.attachment_admission_service import (
    AttachmentAdmissionService,
    AttachmentUploadRequest,
)
from apps.api.app.services.attachment_object_service import AttachmentObjectService
from packages.schemas.attachment_types import ClaimedProcessingJob, ProcessingStage
from packages.schemas.search_index_types import (
    ClaimedSearchIndexJob,
    JobClaimRejected,
    SearchCollectionFamily,
    SearchIndexOperation,
)

if os.name == "nt":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


class _Writer:
    async def write(self, chunk: bytes) -> None:
        return None

    async def complete(self) -> None:
        return None

    async def abort(self) -> None:
        return None


class _AdmissionStore:
    async def open_quarantine_writer(self, *, key: str) -> _Writer:
        return _Writer()

    async def mark_upload_committed(self, *, key: str) -> None:
        return None


async def _chunks(*values: bytes) -> AsyncIterator[bytes]:
    for value in values:
        yield value


def _column_names(connection: Connection, *, table_name: str) -> set[str]:
    return {column["name"] for column in inspect(connection).get_columns(table_name)}


async def _seed_search_job(factory: async_sessionmaker[AsyncSession]) -> SearchIndexJob:
    tenant = Tenant()
    source_id, source_version_id = uuid4(), uuid4()
    async with factory() as session, session.begin():
        session.add(tenant)
        await session.flush()
        case = Case(tenant_id=tenant.tenant_id)
        session.add(case)
        await session.flush()
        session.add(
            EvidenceSource(
                source_id=source_id,
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_kind="attachment",
                source_role="attachment",
                created_by_type="system",
            )
        )
        session.add(
            EvidenceSourceVersion(
                source_version_id=source_version_id,
                source_id=source_id,
                tenant_id=tenant.tenant_id,
                version_number=1,
                processing_status="indexing",
            )
        )
        await session.flush()
        session.add(
            CaseAttachment(
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_id=source_id,
                current_source_version_id=source_version_id,
                client_request_id=str(uuid4()),
            )
        )
        job = SearchIndexJob(
            tenant_id=tenant.tenant_id,
            operation=SearchIndexOperation.RECONCILE_SOURCE.value,
            collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
            physical_collection="repository-test-v1",
            source_id=source_id,
            source_version_id=source_version_id,
            expected_content_hash="a" * 64,
            embedding_config_version="embedding-test",
            retrieval_config_version="retrieval-test",
            idempotency_key=uuid4().hex * 2,
            available_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        session.add(job)
        await session.flush()
        session.add(
            SourceIndexManifest(
                tenant_id=tenant.tenant_id,
                source_id=source_id,
                source_version_id=source_version_id,
                expected_child_count=0,
                aggregate_identity_hash="b" * 64,
                aggregate_content_hash="c" * 64,
                collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
                physical_collection="repository-test-v1",
                embedding_config_version="embedding-test",
                retrieval_config_version="retrieval-test",
                reconciliation_status="complete",
                proof_at=datetime.now(UTC),
            )
        )
    return job


async def _seed_processing_job(factory: async_sessionmaker[AsyncSession]) -> AttachmentProcessingJob:
    now = datetime.now(UTC)
    async with factory() as session, session.begin():
        tenant = Tenant()
        session.add(tenant)
        await session.flush()
        case = Case(tenant_id=tenant.tenant_id)
        session.add(case)
        await session.flush()
        source_id, source_version_id = uuid4(), uuid4()
        session.add(
            EvidenceSource(
                source_id=source_id,
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_kind="attachment",
                source_role="attachment",
                created_by_type="system",
            )
        )
        session.add(
            EvidenceSourceVersion(
                source_version_id=source_version_id,
                source_id=source_id,
                tenant_id=tenant.tenant_id,
                version_number=1,
                processing_status="uploaded",
            )
        )
        await session.flush()
        attachment = CaseAttachment(
            tenant_id=tenant.tenant_id,
            case_id=case.case_id,
            source_id=source_id,
            current_source_version_id=source_version_id,
            client_request_id=uuid4().hex,
        )
        session.add(attachment)
        await session.flush()
        job = AttachmentProcessingJob(
            tenant_id=tenant.tenant_id,
            case_id=case.case_id,
            attachment_id=attachment.attachment_id,
            source_id=source_id,
            source_version_id=source_version_id,
            current_stage=ProcessingStage.MALWARE_SCAN.value,
            available_at=now - timedelta(seconds=1),
        )
        session.add(job)
        await session.flush()
    return job


@pytest.mark.asyncio
async def test_postgres_search_claim_is_atomic_and_stale_owner_cannot_complete() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL repository integration tests")
    engine = create_async_engine(database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    try:
        job = await _seed_search_job(factory)

        async def claim(worker_id: str) -> ClaimedSearchIndexJob | JobClaimRejected:
            async with factory() as session, session.begin():
                return await SearchIndexJobRepository(session).claim(
                    job_id=job.job_id,
                    worker_id=worker_id,
                    lease_token=uuid4(),
                    now=now,
                    lease_until=now + timedelta(minutes=1),
                )

        first, second = await asyncio.gather(claim("worker-a"), claim("worker-b"))
        claimed = [result for result in (first, second) if isinstance(result, ClaimedSearchIndexJob)]
        rejected = [result for result in (first, second) if isinstance(result, JobClaimRejected)]
        assert len(claimed) == 1
        assert len(rejected) == 1
        assert rejected[0].reason == "lease_held"

        original = claimed[0]
        async with factory() as session, session.begin():
            await session.execute(
                update(SearchIndexJob)
                .where(SearchIndexJob.job_id == job.job_id)
                .values(
                    status="retry_pending",
                    lease_owner=None,
                    lease_token=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                    version=SearchIndexJob.version + 1,
                )
            )
        replacement = await claim("worker-c")
        assert isinstance(replacement, ClaimedSearchIndexJob)
        async with factory() as session, session.begin():
            manifest_id = await session.scalar(
                SourceIndexManifest.__table__.select()
                .with_only_columns(SourceIndexManifest.manifest_id)
                .where(SourceIndexManifest.source_version_id == job.source_version_id)
            )
            assert isinstance(manifest_id, UUID)
            repository = SearchIndexJobRepository(session)
            assert await repository.complete_after_verification(
                job_id=job.job_id,
                lease_owner=original.lease_owner,
                lease_token=original.lease_token,
                expected_version=original.version,
                verification_ref=manifest_id,
                now=now,
            ) is None
            completed = await repository.complete_after_verification(
                job_id=job.job_id,
                lease_owner=replacement.lease_owner,
                lease_token=replacement.lease_token,
                expected_version=replacement.version,
                verification_ref=manifest_id,
                now=now,
            )
            assert completed is not None
            assert completed.status == "completed"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_processing_claim_is_atomic_and_stale_owner_cannot_complete() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL repository integration tests")
    engine = create_async_engine(database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    try:
        job = await _seed_processing_job(factory)

        async def claim(worker_id: str) -> ClaimedProcessingJob | ProcessingClaimRejected:
            async with factory() as session, session.begin():
                return await ProcessingJobRepository(session).claim(
                    processing_job_id=job.processing_job_id,
                    worker_id=worker_id,
                    lease_token=uuid4(),
                    now=now,
                    lease_until=now + timedelta(minutes=1),
                )

        first, second = await asyncio.gather(claim("worker-a"), claim("worker-b"))
        claimed = [result for result in (first, second) if isinstance(result, ClaimedProcessingJob)]
        rejected = [result for result in (first, second) if isinstance(result, ProcessingClaimRejected)]
        assert len(claimed) == 1
        assert len(rejected) == 1

        original = claimed[0]
        async with factory() as session, session.begin():
            replacement = await session.execute(
                update(AttachmentProcessingJob)
                .where(AttachmentProcessingJob.processing_job_id == job.processing_job_id)
                .values(
                    status="retry_pending",
                    available_at=now,
                    lease_owner=None,
                    lease_token=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                    version=AttachmentProcessingJob.version + 1,
                )
                .returning(AttachmentProcessingJob.version)
            )
            assert replacement.scalar_one() == original.version + 1
        replacement_claim = await claim("worker-c")
        assert isinstance(replacement_claim, ClaimedProcessingJob)
        async with factory() as session, session.begin():
            repository = ProcessingJobRepository(session)
            assert await repository.complete(
                processing_job_id=job.processing_job_id,
                lease_owner=original.lease_owner,
                lease_token=original.lease_token,
                expected_version=original.version,
                now=now,
            ) is False
            assert await repository.complete(
                processing_job_id=job.processing_job_id,
                lease_owner=replacement_claim.lease_owner,
                lease_token=replacement_claim.lease_token,
                expected_version=replacement_claim.version,
                now=now,
            ) is True
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_processing_recovery_creates_one_retry_event_under_race() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL repository integration tests")
    engine = create_async_engine(database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    try:
        job = await _seed_processing_job(factory)
        async with factory() as session, session.begin():
            await session.execute(
                update(AttachmentProcessingJob)
                .where(AttachmentProcessingJob.processing_job_id == job.processing_job_id)
                .values(
                    status="processing",
                    lease_owner="crashed-worker",
                    lease_token=uuid4(),
                    lease_expires_at=now - timedelta(minutes=1),
                    heartbeat_at=now - timedelta(minutes=1),
                    version=2,
                )
            )

        async def recover() -> bool:
            async with factory() as session, session.begin():
                return await ProcessingJobRepository(session).recover_expired(
                    processing_job_id=job.processing_job_id,
                    worker_id="watchdog",
                    now=now,
                )

        first, second = await asyncio.gather(recover(), recover())
        assert sorted((first, second)) == [False, True]
        async with factory() as session:
            event_count = await session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(
                    OutboxEvent.reference_id == job.processing_job_id,
                    OutboxEvent.event_type == "attachment.processing.retry.requested",
                )
            )
            assert event_count == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_attachment_admission_creates_one_consistent_transaction() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL repository integration tests")
    engine = create_async_engine(database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session, session.begin():
            tenant = Tenant()
            user = User()
            session.add_all((tenant, user))
            await session.flush()
            membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
            session.add(membership)
            await session.flush()
            case = Case(tenant_id=tenant.tenant_id)
            session.add(case)
            await session.flush()
            session.add_all(
                (
                    MembershipRoleAssignment(
                        membership_id=membership.membership_id,
                        role=HumanRole.CASE_HANDLER.value,
                    ),
                    ResourcePermissionGrant(
                        membership_id=membership.membership_id,
                        resource_type=ResourceType.CASE.value,
                        resource_id=case.case_id,
                        permission=Permission.ATTACHMENT_UPLOAD.value,
                    ),
                )
            )
        async with factory() as authorization_session:
            actor = await AuthorizationService(SecurityRepository(authorization_session)).resolve_human_actor(
                user_id=user.user_id,
                tenant_id=tenant.tenant_id,
                correlation_id="postgres-admission",
            )
            await authorization_session.rollback()
        async with factory() as session:
            store = _AdmissionStore()
            result = await AttachmentAdmissionService(
                session=session,
                authorization=AuthorizationService(SecurityRepository(session)),
                object_service=AttachmentObjectService(store),
                object_store=store,
            ).begin_upload(
                actor=actor,
                request=AttachmentUploadRequest(
                    case_id=case.case_id,
                    client_request_id=uuid4().hex,
                    declared_bytes=5,
                    submitted_mime_type="application/pdf",
                    content=_chunks(b"hello"),
                ),
            )
            reservation = await session.scalar(
                select(AttachmentUploadReservation).where(
                    AttachmentUploadReservation.attachment_id == result.attachment_id
                )
            )
            assert reservation is not None
            assert reservation.status == "completed"
            assert reservation.processing_job_id == result.processing_job_id
            await session.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_orm_column_mappings_match_the_authoritative_postgres_schema() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL repository integration tests")
    engine = create_async_engine(database_url)
    models = (
        CaseAttachment,
        SourcePage,
        SourceChunk,
        SourceChunkRelation,
        AttachmentProcessingJob,
        AttachmentProcessingAttempt,
        AttachmentSafetyFinding,
        AttachmentQuarantineReview,
        AttachmentUploadReservation,
        EvidenceSource,
        EvidenceSourceVersion,
        EvidenceItem,
        EvidenceEvent,
        EvidenceRelation,
        DraftCitation,
        SearchIndexJob,
        SearchIndexJobAttempt,
        SearchIndexVerification,
        SourceIndexManifest,
    )
    try:
        async with engine.connect() as connection:
            for model in models:
                actual = await connection.run_sync(_column_names, table_name=model.__tablename__)
                assert {column.name for column in model.__table__.columns} == actual
    finally:
        await engine.dispose()
