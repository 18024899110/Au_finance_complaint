import asyncio
from dataclasses import replace

from apps.api.app.schemas.runtime_configuration import RuntimeReliabilityConfig
from apps.milvus_worker.composition import (
    MilvusWorkerCompositionConfig,
    composition_config,
    configure_milvus_worker,
)
from apps.milvus_worker.runtime_configuration import (
    ApprovedMilvusWorkerConfiguration,
    MilvusWorkerConfiguration,
)


class _Client:
    def upsert(self, **_: object) -> None: ...

    def delete(self, **_: object) -> None: ...

    def query(self, **_: object) -> list[dict[str, object]]:
        return []


class _Embedder:
    async def embed(self, *, text: str, config_version: str) -> list[float]:
        return [0.1, 0.2]


def _approved() -> ApprovedMilvusWorkerConfiguration:
    parameters = MilvusWorkerConfiguration(
        dense_vector_dimension=2,
        worker_concurrency=1,
        measured_dispatch_send_timeout_milliseconds=1,
        embedding_config_version="embedding-v1",
        retrieval_config_version="retrieval-v1",
        embedding_evaluation_report_ref="evaluation://embedding-v1",
        retrieval_gold_set_report_ref="evaluation://retrieval-gold-v1",
        security_report_ref="evaluation://retrieval-security-v1",
        capacity_report_ref="evaluation://retrieval-capacity-v1",
    )
    reliability = RuntimeReliabilityConfig(
        outbox_batch_size=1,
        dispatcher_lease_seconds=30,
        run_lease_seconds=60,
        heartbeat_seconds=10,
        watchdog_scan_seconds=10,
        sse_poll_milliseconds=250,
        sse_keepalive_seconds=15,
        max_transient_retries=1,
        retry_backoff_base_seconds=1,
        retry_backoff_cap_seconds=2,
        max_message_bytes=1024,
    )
    return ApprovedMilvusWorkerConfiguration(
        configuration_version_id="config-id",
        configuration_version=1,
        parameters=parameters,
        runtime_reliability=reliability,
        physical_collection="case_attachment_chunks_v1",
    )


def test_composition_uses_approved_versions_and_only_index_components() -> None:
    config = composition_config(
        database_url="sqlite+aiosqlite:///:memory:", worker_id="worker-a", approved=_approved()
    )
    runtime = configure_milvus_worker(config=config, client=_Client(), embedder=_Embedder())
    try:
        assert runtime.worker_concurrency == 1
        assert runtime.runner._worker_id == "worker-a"
    finally:
        asyncio.run(runtime.dispose())


def test_composition_rejects_invalid_worker_bounds() -> None:
    config = MilvusWorkerCompositionConfig(
        database_url="sqlite+aiosqlite:///:memory:",
        worker_id="worker-a",
        dense_vector_dimension=2,
        physical_collection="case_attachment_chunks_v1",
        lease_seconds=60,
        heartbeat_seconds=10,
        worker_concurrency=1,
    )
    try:
        replace(config, heartbeat_seconds=60)
    except ValueError:
        return
    raise AssertionError("invalid lease configuration must fail")
