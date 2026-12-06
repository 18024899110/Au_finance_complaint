from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from apps.milvus_worker.job_runner import MilvusIndexJobRunner, MilvusIndexProjection
from apps.milvus_worker.projection_builder import MilvusChunkProjection
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.search_index_types import (
    ClaimedSearchIndexJob,
    SearchCollectionFamily,
    SearchIndexOperation,
)


def _job() -> ClaimedSearchIndexJob:
    return ClaimedSearchIndexJob(
        job_id=uuid4(),
        scope_kind=KnowledgeScopeKind.TENANT,
        tenant_id=uuid4(),
        operation=SearchIndexOperation.UPSERT_CHUNK,
        collection_family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS,
        physical_collection="case_attachment_chunks_test_v1",
        source_id=uuid4(),
        source_version_id=uuid4(),
        chunk_id=uuid4(),
        expected_content_hash="a" * 64,
        embedding_config_version="embedding-test-v1",
        retrieval_config_version="projection-test-v1",
        lease_owner="worker-a",
        lease_token=uuid4(),
        lease_expires_at=datetime(2026, 8, 17, 1, tzinfo=UTC),
        version=2,
    )


class _Repository:
    def __init__(self, job: ClaimedSearchIndexJob | None) -> None:
        self.job = job
        self.completed = 0
        self.retries: list[str] = []

    async def claim(self, **_: object) -> ClaimedSearchIndexJob | None:
        return self.job

    async def complete_chunk_after_strong_readback(self, **_: object) -> object:
        self.completed += 1
        return object()

    async def complete_after_verification(self, **_: object) -> object:
        self.completed += 1
        return object()

    async def complete_delete_after_strong_readback(self, **_: object) -> object:
        self.completed += 1
        return object()

    async def retry_pending(self, **kwargs: object) -> bool:
        self.retries.append(str(kwargs["error_code"]))
        return True

    async def heartbeat(self, **_: object) -> ClaimedSearchIndexJob | None:
        return self.job


class _Loader:
    def __init__(self, projection: MilvusChunkProjection) -> None:
        self.projection = projection

    async def load_projection(self, *, job: ClaimedSearchIndexJob) -> MilvusChunkProjection:
        return self.projection


class _Milvus:
    def __init__(self, projection: MilvusChunkProjection) -> None:
        self.projection = projection
        self.upserts = 0
        self.deleted: set[str] = set()

    async def upsert(self, *, physical_collection: str, projection: MilvusIndexProjection) -> None:
        self.upserts += 1

    async def delete_by_entity_id(self, *, physical_collection: str, entity_id: str) -> None:
        self.deleted.add(entity_id)

    async def query_by_entity_id(self, *, physical_collection: str, entity_id: str) -> dict[str, object] | None:
        if entity_id in self.deleted:
            return None
        return self.projection.to_milvus_record()


class _Verification:
    def __init__(self) -> None:
        self.verification_id = uuid4()


class _VerificationStore:
    def __init__(self) -> None:
        self.recorded = 0

    async def record(self, **_: object) -> _Verification:
        self.recorded += 1
        return _Verification()


class _Reconciler:
    def __init__(self) -> None:
        self.jobs: list[ClaimedSearchIndexJob] = []
        self.manifest_id = uuid4()

    async def reconcile(self, *, job: ClaimedSearchIndexJob) -> UUID:
        self.jobs.append(job)
        return self.manifest_id


def _projection(job: ClaimedSearchIndexJob) -> MilvusChunkProjection:
    assert job.chunk_id is not None
    return MilvusChunkProjection(
        entity_id="b" * 64,
        tenant_id=str(job.tenant_id),
        case_id=str(uuid4()),
        attachment_id=str(uuid4()),
        source_version_id=str(job.source_version_id),
        child_chunk_id=str(job.chunk_id),
        parent_chunk_id=str(uuid4()),
        content_hash=job.expected_content_hash,
        canonical_version="1",
        chunk_config_version="chunking-test-v1",
        projection_config_version=job.retrieval_config_version,
        embedding_config_version=job.embedding_config_version,
        retrieval_config_version=job.retrieval_config_version,
        index_visibility="staged",
        page_start=1,
        page_end=1,
        search_text="authoritative child",
    )


@pytest.mark.asyncio
async def test_duplicate_or_unclaimable_delivery_never_writes_milvus() -> None:
    job = _job()
    milvus = _Milvus(_projection(job))
    await MilvusIndexJobRunner(
        repository=_Repository(None),
        loader=_Loader(_projection(job)),
        milvus=milvus,
        verifications=_VerificationStore(),
        worker_id="worker-a",
        lease_duration=timedelta(seconds=30),
        heartbeat_interval=timedelta(seconds=1),
        clock=lambda: datetime(2026, 8, 17, tzinfo=UTC),
    ).run(job_id=job.job_id)
    assert milvus.upserts == 0


@pytest.mark.asyncio
async def test_claimed_child_is_upserted_strongly_read_back_and_cas_completed() -> None:
    job = _job()
    projection = _projection(job)
    repository = _Repository(job)
    milvus = _Milvus(projection)
    verifications = _VerificationStore()
    await MilvusIndexJobRunner(
        repository=repository,
        loader=_Loader(projection),
        milvus=milvus,
        verifications=verifications,
        worker_id="worker-a",
        lease_duration=timedelta(seconds=30),
        heartbeat_interval=timedelta(seconds=1),
        clock=lambda: datetime(2026, 8, 17, tzinfo=UTC),
    ).run(job_id=job.job_id)
    assert milvus.upserts == 1
    assert verifications.recorded == 1
    assert repository.completed == 1


@pytest.mark.asyncio
async def test_reconcile_job_completes_only_through_the_source_reconciler() -> None:
    job = _job().model_copy(
        update={"operation": SearchIndexOperation.RECONCILE_SOURCE, "chunk_id": None}
    )
    repository = _Repository(job)
    reconciler = _Reconciler()
    milvus = _Milvus(_projection(_job()))

    await MilvusIndexJobRunner(
        repository=repository,
        loader=_Loader(_projection(_job())),
        milvus=milvus,
        verifications=_VerificationStore(),
        reconciler=reconciler,
        worker_id="worker-a",
        lease_duration=timedelta(seconds=30),
        heartbeat_interval=timedelta(seconds=1),
        clock=lambda: datetime(2026, 8, 17, tzinfo=UTC),
    ).run(job_id=job.job_id)

    assert reconciler.jobs == [job]
    assert repository.completed == 1
    assert milvus.upserts == 0


@pytest.mark.asyncio
async def test_delete_job_removes_entity_and_requires_strong_absence_readback() -> None:
    job = _job().model_copy(
        update={
            "operation": SearchIndexOperation.DELETE_CHUNK,
            "collection_family": SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS,
        }
    )
    projection = _projection(job)
    repository = _Repository(job)
    milvus = _Milvus(projection)
    await MilvusIndexJobRunner(
        repository=repository,
        loader=_Loader(projection),
        milvus=milvus,
        verifications=_VerificationStore(),
        worker_id="worker-a",
        lease_duration=timedelta(seconds=30),
        heartbeat_interval=timedelta(seconds=1),
        clock=lambda: datetime(2026, 8, 17, tzinfo=UTC),
    ).run(job_id=job.job_id)
    assert milvus.deleted
    assert repository.completed == 1
