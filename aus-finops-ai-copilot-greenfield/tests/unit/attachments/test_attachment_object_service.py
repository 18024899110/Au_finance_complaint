from collections.abc import AsyncIterator
from uuid import uuid4

import pytest

from apps.api.app.services.attachment_object_service import (
    AttachmentObjectService,
    EmptyAttachmentUpload,
    UploadLimitExceeded,
    policy_quarantine_object_key,
)


class InMemoryWriter:
    def __init__(self) -> None:
        self.chunks: list[bytes] = []
        self.completed = False
        self.aborted = False

    async def write(self, chunk: bytes) -> None:
        self.chunks.append(chunk)

    async def complete(self) -> None:
        self.completed = True

    async def abort(self) -> None:
        self.aborted = True


class InMemoryObjectStore:
    def __init__(self) -> None:
        self.key: str | None = None
        self.writer = InMemoryWriter()

    async def open_quarantine_writer(self, *, key: str) -> InMemoryWriter:
        self.key = key
        return self.writer


async def chunks(*values: bytes) -> AsyncIterator[bytes]:
    for value in values:
        yield value


@pytest.mark.asyncio
async def test_streamed_upload_uses_opaque_key_and_returns_only_storage_reference() -> None:
    store = InMemoryObjectStore()
    tenant_id, case_id, attachment_id, version_id = uuid4(), uuid4(), uuid4(), uuid4()

    result = await AttachmentObjectService(store).stream_to_quarantine(
        tenant_id=tenant_id,
        case_id=case_id,
        attachment_id=attachment_id,
        source_version_id=version_id,
        content=chunks(b"hello", b" world"),
        max_bytes=20,
    )

    assert store.key == f"quarantine/{tenant_id}/{case_id}/{attachment_id}/{version_id}/original"
    assert result.storage_key == store.key
    assert result.byte_count == 11
    assert result.sha256 == "b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9"
    assert store.writer.completed is True
    assert store.writer.aborted is False


@pytest.mark.asyncio
async def test_stream_limit_breach_aborts_incomplete_object() -> None:
    store = InMemoryObjectStore()

    with pytest.raises(UploadLimitExceeded):
        await AttachmentObjectService(store).stream_to_quarantine(
            tenant_id=uuid4(),
            case_id=uuid4(),
            attachment_id=uuid4(),
            source_version_id=uuid4(),
            content=chunks(b"123", b"456"),
            max_bytes=5,
        )

    assert store.writer.completed is False
    assert store.writer.aborted is True


@pytest.mark.asyncio
async def test_empty_upload_is_rejected_and_aborted() -> None:
    store = InMemoryObjectStore()

    with pytest.raises(EmptyAttachmentUpload):
        await AttachmentObjectService(store).stream_to_quarantine(
            tenant_id=uuid4(),
            case_id=uuid4(),
            attachment_id=uuid4(),
            source_version_id=uuid4(),
            content=chunks(),
            max_bytes=5,
        )

    assert store.writer.aborted is True


@pytest.mark.asyncio
async def test_policy_upload_uses_a_separate_opaque_quarantine_key() -> None:
    store = InMemoryObjectStore()
    tenant_id, policy_id, source_version_id = uuid4(), uuid4(), uuid4()
    key = policy_quarantine_object_key(
        tenant_id=tenant_id,
        policy_id=policy_id,
        source_version_id=source_version_id,
    )

    result = await AttachmentObjectService(store).stream_to_quarantine_key(
        key=key,
        content=chunks(b"policy"),
        max_bytes=10,
    )

    assert store.key == f"quarantine/{tenant_id}/policy/{policy_id}/{source_version_id}/original"
    assert result.storage_key == store.key
    assert "filename" not in result.storage_key
