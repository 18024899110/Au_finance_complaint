from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest

from apps.worker.worker.services.attachment_processing_workspace import (
    AttachmentProcessingWorkspace,
    AttachmentWorkspaceUnavailable,
)
from packages.schemas.attachment_types import ClaimedProcessingJob, ProcessingStage


class _Client:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects
        self.puts: list[dict[str, object]] = []

    def get_object(self, **kwargs: object) -> dict[str, object]:
        return {"Body": BytesIO(self.objects[str(kwargs["Key"])])}

    def put_object(self, **kwargs: object) -> None:
        self.puts.append(kwargs)


def _job() -> ClaimedProcessingJob:
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    return ClaimedProcessingJob(
        processing_job_id=uuid4(),
        tenant_id=uuid4(),
        case_id=uuid4(),
        attachment_id=uuid4(),
        source_version_id=uuid4(),
        current_stage=ProcessingStage.MALWARE_SCAN,
        lease_owner="worker",
        lease_token=uuid4(),
        lease_expires_at=now + timedelta(minutes=1),
        version=1,
    )


@pytest.mark.asyncio
async def test_workspace_uses_opaque_refs_and_cleans_both_temporary_files(tmp_path: Path) -> None:
    work_root = tmp_path / "work"
    raw_key = "quarantine/tenant/case/attachment/version/original"
    client = _Client({raw_key: b"source document"})
    workspace = AttachmentProcessingWorkspace(client=client, bucket="attachments", work_root=work_root)

    prepared = await workspace.prepare_for_sanitizer(raw_storage_ref=raw_key)
    assert prepared.sanitizer_input_ref.startswith("attachment-input/")
    assert raw_key not in prepared.sanitizer_input_ref
    assert (work_root / "inbox" / prepared.sanitizer_input_ref).read_bytes() == b"source document"

    sanitized_ref = "sanitized/result.pdf"
    output = work_root / "outbox" / sanitized_ref
    output.parent.mkdir(parents=True)
    output.write_bytes(b"%PDF-safe")
    job = _job()
    safe_key = await workspace.persist_sanitized(
        job=job,
        sanitized_object_ref=sanitized_ref,
        expected_sha256=hashlib.sha256(b"%PDF-safe").hexdigest(),
    )

    assert safe_key == f"safe/{job.tenant_id}/{job.case_id}/{job.attachment_id}/{job.source_version_id}/document.pdf"
    assert client.puts[0]["Key"] == safe_key
    assert not output.exists()
    await workspace.discard_prepared(prepared=prepared)
    assert not (work_root / "inbox" / prepared.sanitizer_input_ref).exists()


@pytest.mark.asyncio
async def test_workspace_rejects_arbitrary_paths_and_checksum_mismatch(tmp_path: Path) -> None:
    workspace = AttachmentProcessingWorkspace(client=_Client({}), bucket="attachments", work_root=tmp_path)
    with pytest.raises(AttachmentWorkspaceUnavailable, match="invalid_quarantine"):
        await workspace.prepare_for_sanitizer(raw_storage_ref="safe/not-an-input.pdf")

    output = tmp_path / "outbox" / "sanitized/result.pdf"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"%PDF-safe")
    with pytest.raises(AttachmentWorkspaceUnavailable, match="checksum_mismatch"):
        await workspace.persist_sanitized(
            job=_job(),
            sanitized_object_ref="sanitized/result.pdf",
            expected_sha256="a" * 64,
        )
    assert not output.exists()
