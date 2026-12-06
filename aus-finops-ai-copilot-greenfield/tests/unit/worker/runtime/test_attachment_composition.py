from __future__ import annotations

from pathlib import Path

import pytest

from apps.worker.worker import attachment_composition
from apps.worker.worker.attachment_composition import (
    AttachmentProcessingCompositionConfig,
    configure_attachment_processing_worker,
)
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.untrusted_content import UntrustedContentConfig


class _ObjectClient:
    def get_object(self, **kwargs: object) -> dict[str, object]:
        raise AssertionError("composition must not access object storage")

    def put_object(self, **kwargs: object) -> object:
        raise AssertionError("composition must not access object storage")


def _config(*, heartbeat_seconds: int = 10) -> AttachmentProcessingCompositionConfig:
    return AttachmentProcessingCompositionConfig(
        database_url="sqlite+aiosqlite://",
        worker_id="attachment-worker-1",
        object_bucket="case-attachments",
        work_root=Path("/work"),
        clamav_host="clamav",
        clamav_port=3310,
        clamav_timeout_seconds=10,
        sanitizer_base_url="http://document-sanitizer:8080",
        sanitizer_timeout_seconds=10,
        ocr_base_url="http://document-sanitizer:8080",
        ocr_timeout_seconds=10,
        preprocessing_config_version="document-ocr-v1",
        chunking=ChunkingConfig(
            tokenizer_identity="whitespace-v1",
            parent_max_tokens=100,
            child_max_tokens=20,
            child_overlap_tokens=2,
            boundary_policy="paragraph",
            version="chunk-v1",
            search_projection_config_version="chunk-v1",
        ),
        untrusted_content=UntrustedContentConfig(
            version="untrusted-v1", instruction_markers=("ignore previous instructions",)
        ),
        physical_collection="case_attachment_chunks_v1",
        embedding_config_version="embedding-v1",
        retrieval_config_version="retrieval-v1",
        lease_seconds=60,
        heartbeat_seconds=heartbeat_seconds,
        worker_concurrency=1,
    )


def test_composition_rejects_invalid_lease_timing() -> None:
    with pytest.raises(ValueError, match="lease and heartbeat"):
        _config(heartbeat_seconds=60)


def test_composition_registers_only_attachment_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    configured: list[object] = []
    monkeypatch.setattr(
        attachment_composition,
        "configure_attachment_processing_runner",
        lambda runner: configured.append(runner),
    )

    runtime = configure_attachment_processing_worker(config=_config(), object_client=_ObjectClient())

    assert runtime.runner is configured[0]
    assert runtime.runner.__class__.__name__ == "ProcessingJobRunner"
