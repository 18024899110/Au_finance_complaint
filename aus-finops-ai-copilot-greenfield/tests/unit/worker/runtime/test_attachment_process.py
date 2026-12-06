from __future__ import annotations

import pytest

from apps.worker.worker.attachment_process import (
    attachment_processing_infrastructure_from_environment,
)


def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        "DATABASE_URL": "sqlite+aiosqlite://",
        "ATTACHMENT_PROCESSING_WORKER_ID": "attachment-worker-1",
        "ATTACHMENT_PROCESSING_S3_BUCKET": "case-attachments",
        "ATTACHMENT_PROCESSING_WORK_ROOT": "/work",
        "ATTACHMENT_PROCESSING_CLAMAV_HOST": "clamav",
        "ATTACHMENT_PROCESSING_CLAMAV_PORT": "3310",
        "ATTACHMENT_PROCESSING_SANITIZER_BASE_URL": "http://document-sanitizer:8080",
        "ATTACHMENT_PROCESSING_OCR_BASE_URL": "http://document-sanitizer:8080",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def test_infrastructure_requires_explicit_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    _environment(monkeypatch)
    monkeypatch.delenv("ATTACHMENT_PROCESSING_CLAMAV_HOST")
    with pytest.raises(ValueError, match="CLAMAV_HOST"):
        attachment_processing_infrastructure_from_environment()


def test_infrastructure_rejects_non_http_sanitizer_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    _environment(monkeypatch)
    monkeypatch.setenv("ATTACHMENT_PROCESSING_SANITIZER_BASE_URL", "document-sanitizer:8080")
    with pytest.raises(ValueError, match="SANITIZER_BASE_URL"):
        attachment_processing_infrastructure_from_environment()


def test_infrastructure_loads_only_deployment_values(monkeypatch: pytest.MonkeyPatch) -> None:
    _environment(monkeypatch)
    config = attachment_processing_infrastructure_from_environment()
    assert config.clamav_host == "clamav"
    assert config.object_bucket == "case-attachments"
