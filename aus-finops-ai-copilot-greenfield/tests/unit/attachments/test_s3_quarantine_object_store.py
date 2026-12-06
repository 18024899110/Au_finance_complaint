from __future__ import annotations

from typing import Any

import pytest

from apps.api.app.storage.s3_quarantine_object_store import S3QuarantineObjectStore

PART_SIZE = 5 * 1024 * 1024


class RecordingS3Client:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.upload_id = "upload-1"

    def create_multipart_upload(self, **kwargs: Any) -> dict[str, str]:
        self.calls.append(("create_multipart_upload", kwargs))
        return {"UploadId": self.upload_id}

    def upload_part(self, **kwargs: Any) -> dict[str, str]:
        self.calls.append(("upload_part", kwargs))
        return {"ETag": f"part-{kwargs['PartNumber']}"}

    def complete_multipart_upload(self, **kwargs: Any) -> None:
        self.calls.append(("complete_multipart_upload", kwargs))

    def abort_multipart_upload(self, **kwargs: Any) -> None:
        self.calls.append(("abort_multipart_upload", kwargs))

    def put_object_tagging(self, **kwargs: Any) -> None:
        self.calls.append(("put_object_tagging", kwargs))


@pytest.mark.asyncio
async def test_writer_buffers_bounded_parts_and_completes_without_a_public_url() -> None:
    client = RecordingS3Client()
    store = S3QuarantineObjectStore(client=client, bucket="case-attachments", part_size_bytes=PART_SIZE)

    writer = await store.open_quarantine_writer(key="quarantine/tenant/case/attachment/version/original")
    await writer.write(b"1" * (PART_SIZE - 2))
    await writer.write(b"2" * 4)
    await writer.complete()

    assert [name for name, _ in client.calls] == [
        "create_multipart_upload",
        "upload_part",
        "upload_part",
        "complete_multipart_upload",
    ]
    _, create_args = client.calls[0]
    assert create_args == {
        "Bucket": "case-attachments",
        "Key": "quarantine/tenant/case/attachment/version/original",
        "Tagging": "admission_state=uncommitted",
    }
    _, complete_args = client.calls[-1]
    assert complete_args["MultipartUpload"]["Parts"] == [
        {"ETag": "part-1", "PartNumber": 1},
        {"ETag": "part-2", "PartNumber": 2},
    ]

    await store.mark_upload_committed(key="quarantine/tenant/case/attachment/version/original")
    assert client.calls[-1] == (
        "put_object_tagging",
        {
            "Bucket": "case-attachments",
            "Key": "quarantine/tenant/case/attachment/version/original",
            "Tagging": {"TagSet": [{"Key": "admission_state", "Value": "committed"}]},
        },
    )


@pytest.mark.asyncio
async def test_abort_removes_an_incomplete_multipart_upload() -> None:
    client = RecordingS3Client()
    store = S3QuarantineObjectStore(client=client, bucket="case-attachments", part_size_bytes=PART_SIZE)

    writer = await store.open_quarantine_writer(key="quarantine/tenant/case/attachment/version/original")
    await writer.write(b"123")
    await writer.abort()

    assert client.calls[-1] == (
        "abort_multipart_upload",
        {
            "Bucket": "case-attachments",
            "Key": "quarantine/tenant/case/attachment/version/original",
            "UploadId": "upload-1",
        },
    )


@pytest.mark.asyncio
async def test_writer_rejects_use_after_completion() -> None:
    client = RecordingS3Client()
    store = S3QuarantineObjectStore(client=client, bucket="case-attachments", part_size_bytes=PART_SIZE)
    writer = await store.open_quarantine_writer(key="quarantine/tenant/case/attachment/version/original")

    await writer.write(b"123")
    await writer.complete()

    with pytest.raises(RuntimeError, match="already completed"):
        await writer.write(b"456")
