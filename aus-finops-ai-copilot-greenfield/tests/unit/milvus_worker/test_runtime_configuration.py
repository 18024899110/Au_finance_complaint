from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from apps.api.app.models.search_collection import (
    SearchCollectionFamilyState,
    SearchCollectionVersion,
)
from apps.api.app.models.security import ConfigurationVersion
from apps.milvus_worker.runtime_configuration import (
    MilvusWorkerConfiguration,
    MilvusWorkerConfigurationUnavailable,
    load_approved_milvus_worker_configuration,
)
from packages.schemas.search_index_types import SearchCollectionFamily


def _payload() -> dict[str, object]:
    return {
        "dense_vector_dimension": 8,
        "worker_concurrency": 1,
        "measured_dispatch_send_timeout_milliseconds": 1_000,
        "embedding_config_version": "embedding-v1",
        "retrieval_config_version": "retrieval-v1",
        "embedding_evaluation_report_ref": "evaluation://embedding-v1",
        "retrieval_gold_set_report_ref": "evaluation://retrieval-gold-v1",
        "security_report_ref": "evaluation://retrieval-security-v1",
        "capacity_report_ref": "evaluation://retrieval-capacity-v1",
    }


def _reliability_payload() -> dict[str, object]:
    return {
        "outbox_batch_size": 10,
        "dispatcher_lease_seconds": 30,
        "run_lease_seconds": 60,
        "heartbeat_seconds": 10,
        "watchdog_scan_seconds": 10,
        "sse_poll_milliseconds": 250,
        "sse_keepalive_seconds": 15,
        "max_transient_retries": 3,
        "retry_backoff_base_seconds": 2,
        "retry_backoff_cap_seconds": 60,
        "max_message_bytes": 32768,
    }


def _configuration(key: str, payload: dict[str, object]) -> ConfigurationVersion:
    return ConfigurationVersion(
        configuration_version_id=uuid4(),
        key=key,
        version=1,
        schema_version="1",
        payload=payload,
        payload_hash="a" * 64,
        status="active",
        created_by=uuid4(),
    )


def _collection(*, report_ref: str = "evaluation://retrieval-gold-v1") -> SearchCollectionVersion:
    return SearchCollectionVersion(
        collection_version_id=uuid4(),
        family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        physical_collection="case_attachment_chunks_v1",
        schema_version="1",
        embedding_config_version="embedding-v1",
        retrieval_config_version="retrieval-v1",
        build_status="ready",
        reconciliation_status="complete",
        gold_set_report_ref=report_ref,
        security_report_ref="evaluation://retrieval-security-v1",
        capacity_report_ref="evaluation://retrieval-capacity-v1",
        health_status="healthy",
        version=1,
    )


def test_configuration_requires_explicit_evaluation_fields() -> None:
    payload = _payload()
    payload.pop("embedding_evaluation_report_ref")
    with pytest.raises(ValueError):
        MilvusWorkerConfiguration.model_validate(payload)


@pytest.mark.asyncio
async def test_loader_requires_active_healthy_alias_and_matching_evidence() -> None:
    collection = _collection()
    state = SearchCollectionFamilyState(
        family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        current_collection_version_id=collection.collection_version_id,
        current_physical_collection=collection.physical_collection,
        version=1,
    )
    session = AsyncMock()
    session.scalar.side_effect = [
        _configuration("milvus.worker.v1", _payload()),
        _configuration("runtime.reliability", _reliability_payload()),
        collection,
    ]
    session.get.return_value = state

    loaded = await load_approved_milvus_worker_configuration(session)

    assert loaded.physical_collection == collection.physical_collection
    assert loaded.parameters.dense_vector_dimension == 8
    assert loaded.runtime_reliability.run_lease_seconds == 60


@pytest.mark.asyncio
async def test_loader_rejects_report_drift() -> None:
    collection = _collection(report_ref="evaluation://different-gold-v1")
    state = SearchCollectionFamilyState(
        family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        current_collection_version_id=collection.collection_version_id,
        current_physical_collection=collection.physical_collection,
        version=1,
    )
    session = AsyncMock()
    session.scalar.side_effect = [
        _configuration("milvus.worker.v1", _payload()),
        _configuration("runtime.reliability", _reliability_payload()),
        collection,
    ]
    session.get.return_value = state

    with pytest.raises(MilvusWorkerConfigurationUnavailable, match="configuration_drift"):
        await load_approved_milvus_worker_configuration(session)
