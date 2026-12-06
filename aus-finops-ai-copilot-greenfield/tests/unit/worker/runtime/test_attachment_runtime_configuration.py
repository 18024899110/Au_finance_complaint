from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from apps.api.app.models.search_collection import (
    SearchCollectionFamilyState,
    SearchCollectionVersion,
)
from apps.api.app.models.security import ConfigurationVersion
from apps.worker.worker.attachment_runtime_configuration import (
    AttachmentProcessingConfiguration,
    AttachmentProcessingConfigurationUnavailable,
    load_approved_attachment_processing_configuration,
)
from packages.schemas.search_index_types import SearchCollectionFamily


def _payload() -> dict[str, object]:
    return {
        "preprocessing_config_version": "document-ocr-v1",
        "chunking": {
            "tokenizer_identity": "whitespace-v1",
            "parent_max_tokens": 100,
            "child_max_tokens": 20,
            "child_overlap_tokens": 2,
            "boundary_policy": "paragraph",
            "version": "chunk-v1",
            "search_projection_config_version": "chunk-v1",
        },
        "untrusted_content": {
            "version": "untrusted-v1",
            "instruction_markers": ["ignore previous instructions"],
        },
        "embedding_config_version": "embedding-v1",
        "retrieval_config_version": "retrieval-v1",
        "clamav_timeout_seconds": 10,
        "sanitizer_timeout_seconds": 10,
        "ocr_timeout_seconds": 10,
        "worker_concurrency": 1,
        "measured_dispatch_send_timeout_milliseconds": 1_000,
        "document_ocr_gold_set_ref": "evaluation://document-ocr-gold-v1",
        "document_ocr_report_ref": "evaluation://document-ocr-report-v1",
        "file_safety_report_ref": "evaluation://file-safety-report-v1",
    }


def test_configuration_requires_explicit_evaluation_and_worker_values() -> None:
    payload = _payload()
    payload.pop("worker_concurrency")
    with pytest.raises(ValueError):
        AttachmentProcessingConfiguration.model_validate(payload)


def test_configuration_rejects_undeclared_parameters() -> None:
    with pytest.raises(ValueError):
        AttachmentProcessingConfiguration.model_validate(_payload() | {"implicit_default": True})


def test_unavailable_error_does_not_expose_configuration_content() -> None:
    error = AttachmentProcessingConfigurationUnavailable("attachment_collection_alias_unavailable")
    assert "attachment_collection_alias_unavailable" in str(error)
    assert "document-ocr" not in str(error)


@pytest.mark.asyncio
async def test_loader_rejects_missing_active_configuration() -> None:
    session = AsyncMock()
    session.scalar.return_value = None

    with pytest.raises(AttachmentProcessingConfigurationUnavailable, match="active_configuration_missing"):
        await load_approved_attachment_processing_configuration(session)


@pytest.mark.asyncio
async def test_loader_requires_an_approved_healthy_alias_with_matching_versions() -> None:
    processing = ConfigurationVersion(
        configuration_version_id=uuid4(),
        key="attachment.processing.v1",
        version=1,
        schema_version="1",
        payload=_payload(),
        payload_hash="a" * 64,
        status="active",
        created_by=uuid4(),
    )
    reliability = ConfigurationVersion(
        configuration_version_id=uuid4(),
        key="runtime.reliability",
        version=1,
        schema_version="1",
        payload={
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
        },
        payload_hash="b" * 64,
        status="active",
        created_by=uuid4(),
    )
    collection = SearchCollectionVersion(
        collection_version_id=uuid4(),
        family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        physical_collection="case_attachment_chunks_v1",
        schema_version="1",
        embedding_config_version="embedding-v1",
        retrieval_config_version="retrieval-v1",
        build_status="ready",
        reconciliation_status="complete",
        gold_set_report_ref="evaluation://retrieval-gold-v1",
        security_report_ref="evaluation://retrieval-security-v1",
        capacity_report_ref="evaluation://retrieval-capacity-v1",
        health_status="healthy",
        version=1,
    )
    state = SearchCollectionFamilyState(
        family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        current_collection_version_id=collection.collection_version_id,
        current_physical_collection=collection.physical_collection,
        version=1,
    )
    session = AsyncMock()
    session.scalar.side_effect = [processing, reliability, collection]
    session.get.return_value = state

    loaded = await load_approved_attachment_processing_configuration(session)

    assert loaded.physical_collection == "case_attachment_chunks_v1"
    assert loaded.runtime_reliability.run_lease_seconds == 60


@pytest.mark.asyncio
async def test_loader_rejects_collection_configuration_drift() -> None:
    processing = ConfigurationVersion(
        configuration_version_id=uuid4(),
        key="attachment.processing.v1",
        version=1,
        schema_version="1",
        payload=_payload(),
        payload_hash="a" * 64,
        status="active",
        created_by=uuid4(),
    )
    reliability = ConfigurationVersion(
        configuration_version_id=uuid4(),
        key="runtime.reliability",
        version=1,
        schema_version="1",
        payload={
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
        },
        payload_hash="b" * 64,
        status="active",
        created_by=uuid4(),
    )
    collection = SearchCollectionVersion(
        collection_version_id=uuid4(),
        family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        physical_collection="case_attachment_chunks_v1",
        schema_version="1",
        embedding_config_version="different-embedding-v1",
        retrieval_config_version="retrieval-v1",
        build_status="ready",
        reconciliation_status="complete",
        gold_set_report_ref="evaluation://retrieval-gold-v1",
        security_report_ref="evaluation://retrieval-security-v1",
        capacity_report_ref="evaluation://retrieval-capacity-v1",
        health_status="healthy",
        version=1,
    )
    state = SearchCollectionFamilyState(
        family=SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value,
        current_collection_version_id=collection.collection_version_id,
        current_physical_collection=collection.physical_collection,
        version=1,
    )
    session = AsyncMock()
    session.scalar.side_effect = [processing, reliability, collection]
    session.get.return_value = state

    with pytest.raises(AttachmentProcessingConfigurationUnavailable, match="configuration_drift"):
        await load_approved_attachment_processing_configuration(session)
