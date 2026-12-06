"""Bounded streaming into opaque quarantine object storage."""
from __future__ import annotations

import hashlib
from collections.abc import AsyncIterable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


class UploadLimitExceeded(ValueError):
    """The caller exceeded the already-authorized byte reservation."""


class EmptyAttachmentUpload(ValueError):
    """An empty object cannot enter the attachment safety pipeline."""


class UploadChunkTooLarge(ValueError):
    """The caller did not honor the bounded upload streaming contract."""


class QuarantineObjectWriter(Protocol):
    # 1. 输入：调用方传入的 self、chunk。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 QuarantineObjectWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def write(self, chunk: bytes) -> None: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 QuarantineObjectWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def complete(self) -> None: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 QuarantineObjectWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def abort(self) -> None: ...


class QuarantineObjectStore(Protocol):
    # 1. 输入：调用方传入的 self、key。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 QuarantineObjectStore 所属的业务约束。
    # 3. 输出：返回签名约定的 QuarantineObjectWriter；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def open_quarantine_writer(self, *, key: str) -> QuarantineObjectWriter: ...


class QuarantineAdmissionStore(QuarantineObjectStore, Protocol):
    # 1. 输入：调用方传入的 self、key。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 QuarantineAdmissionStore 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def mark_upload_committed(self, *, key: str) -> None: ...


@dataclass(frozen=True, slots=True)
class StoredQuarantineObject:
    storage_key: str
    byte_count: int
    sha256: str


class AttachmentObjectService:
    # 1. 输入：调用方传入的 self、store、max_stream_chunk_bytes。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentObjectService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, store: QuarantineObjectStore, *, max_stream_chunk_bytes: int = 1024 * 1024) -> None:
        if max_stream_chunk_bytes <= 0:
            raise ValueError("max_stream_chunk_bytes must be positive")
        self._store = store
        self._max_stream_chunk_bytes = max_stream_chunk_bytes

    # 1. 输入：调用方传入的 self、tenant_id、case_id、attachment_id、source_version_id、content、max_bytes。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentObjectService 所属的业务约束。
    # 3. 输出：返回签名约定的 StoredQuarantineObject；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def stream_to_quarantine(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        attachment_id: UUID,
        source_version_id: UUID,
        content: AsyncIterable[bytes],
        max_bytes: int,
    ) -> StoredQuarantineObject:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        return await self.stream_to_quarantine_key(
            key=quarantine_object_key(
                tenant_id=tenant_id,
                case_id=case_id,
                attachment_id=attachment_id,
                source_version_id=source_version_id,
            ),
            content=content,
            max_bytes=max_bytes,
        )

    # 1. 输入：调用方传入的 self、key、content、max_bytes。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentObjectService 所属的业务约束。
    # 3. 输出：返回签名约定的 StoredQuarantineObject；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def stream_to_quarantine_key(
        self, *, key: str, content: AsyncIterable[bytes], max_bytes: int
    ) -> StoredQuarantineObject:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        if not key.startswith("quarantine/"):
            raise ValueError("quarantine object key is required")
        writer = await self._store.open_quarantine_writer(key=key)
        digest = hashlib.sha256()
        byte_count = 0
        try:
            async for chunk in content:
                if not isinstance(chunk, bytes) or not chunk:
                    raise ValueError("Upload stream chunks must be non-empty bytes")
                if len(chunk) > self._max_stream_chunk_bytes:
                    raise UploadChunkTooLarge("Upload stream chunk exceeds the bounded streaming limit")
                byte_count += len(chunk)
                if byte_count > max_bytes:
                    raise UploadLimitExceeded("Attachment upload exceeds its byte limit")
                digest.update(chunk)
                await writer.write(chunk)
            if byte_count == 0:
                raise EmptyAttachmentUpload("Attachment upload is empty")
            await writer.complete()
        except BaseException:
            try:
                await writer.abort()
            except Exception:
                pass
            raise
        return StoredQuarantineObject(storage_key=key, byte_count=byte_count, sha256=digest.hexdigest())


# 1. 输入：调用方传入的 tenant_id、case_id、attachment_id、source_version_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def quarantine_object_key(
    *, tenant_id: UUID, case_id: UUID, attachment_id: UUID, source_version_id: UUID
) -> str:
    return f"quarantine/{tenant_id}/{case_id}/{attachment_id}/{source_version_id}/original"


# 1. 输入：调用方传入的 tenant_id、policy_id、source_version_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def policy_quarantine_object_key(*, tenant_id: UUID, policy_id: UUID, source_version_id: UUID) -> str:
    return f"quarantine/{tenant_id}/policy/{policy_id}/{source_version_id}/original"
