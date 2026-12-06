"""Composition root for the dedicated attachment Milvus Worker."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from apps.milvus_worker.job_runner import MilvusIndexJobRunner
from apps.milvus_worker.milvus_writer import (
    EmbeddingProvider,
    MilvusWriteClient,
    PyMilvusIndexWriter,
)
from apps.milvus_worker.postgres_ports import (
    PostgresChunkProjectionLoader,
    PostgresSearchIndexJobPort,
    PostgresSourceReconciler,
    PostgresVerificationStore,
)
from apps.milvus_worker.runtime_configuration import ApprovedMilvusWorkerConfiguration
from apps.milvus_worker.tasks import configure_index_job_runner
from packages.retrieval.milvus_access import MilvusServiceAccount


@dataclass(frozen=True, slots=True)
class MilvusWorkerCompositionConfig:
    database_url: str
    worker_id: str
    dense_vector_dimension: int
    physical_collection: str
    lease_seconds: int
    heartbeat_seconds: int
    worker_concurrency: int

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusWorkerCompositionConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if not self.database_url.strip() or not self.worker_id.strip() or not self.physical_collection.strip():
            raise ValueError("Milvus Worker database, identity and collection are required")
        if (
            self.dense_vector_dimension <= 0
            or self.lease_seconds <= 0
            or self.heartbeat_seconds <= 0
            or self.heartbeat_seconds >= self.lease_seconds
            or self.worker_concurrency <= 0
        ):
            raise ValueError("Milvus Worker dimensions, leases and concurrency must be positive and ordered")


@dataclass(slots=True)
class MilvusWorkerRuntime:
    engine: AsyncEngine
    runner: MilvusIndexJobRunner
    worker_concurrency: int

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusWorkerRuntime 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def dispose(self) -> None:
        await self.engine.dispose()


# 1. 输入：调用方传入的 config、client、embedder。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MilvusWorkerRuntime；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def configure_milvus_worker(
    *,
    config: MilvusWorkerCompositionConfig,
    client: MilvusWriteClient,
    embedder: EmbeddingProvider,
) -> MilvusWorkerRuntime:
    """Build only the indexing components; no API, retrieval reader or raw object store is wired."""
    engine = create_async_engine(config.database_url, pool_pre_ping=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    writer = PyMilvusIndexWriter(
        account=MilvusServiceAccount.INDEX_WORKER,
        client=client,
        embedder=embedder,
        dense_dimension=config.dense_vector_dimension,
        managed_collections=frozenset({config.physical_collection}),
    )
    runner = MilvusIndexJobRunner(
        repository=PostgresSearchIndexJobPort(sessions),
        loader=PostgresChunkProjectionLoader(sessions),
        milvus=writer,
        verifications=PostgresVerificationStore(sessions),
        reconciler=PostgresSourceReconciler(
            session_factory=sessions,
            milvus=writer,
            clock=lambda: datetime.now().astimezone(),
        ),
        worker_id=config.worker_id,
        lease_duration=timedelta(seconds=config.lease_seconds),
        heartbeat_interval=timedelta(seconds=config.heartbeat_seconds),
        clock=lambda: datetime.now().astimezone(),
    )
    configure_index_job_runner(runner)
    return MilvusWorkerRuntime(
        engine=engine,
        runner=runner,
        worker_concurrency=config.worker_concurrency,
    )


# 1. 输入：调用方传入的 database_url、worker_id、approved。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MilvusWorkerCompositionConfig；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def composition_config(
    *, database_url: str, worker_id: str, approved: ApprovedMilvusWorkerConfiguration
) -> MilvusWorkerCompositionConfig:
    return MilvusWorkerCompositionConfig(
        database_url=database_url,
        worker_id=worker_id,
        dense_vector_dimension=approved.parameters.dense_vector_dimension,
        physical_collection=approved.physical_collection,
        lease_seconds=approved.runtime_reliability.run_lease_seconds,
        heartbeat_seconds=approved.runtime_reliability.heartbeat_seconds,
        worker_concurrency=approved.parameters.worker_concurrency,
    )
