"""Controlled bridge between application object storage and the isolated CDR workspace."""
from __future__ import annotations

import asyncio
import hashlib
import os
from pathlib import Path
from typing import Protocol, cast

from apps.worker.worker.services.case_attachment_processor import PreparedAttachmentInput
from packages.schemas.attachment_types import ClaimedProcessingJob

MAX_ATTACHMENT_BYTES = 20_000_000


class ObjectBody(Protocol):
    # 1. 输入：调用方传入的 self、amount。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ObjectBody 所属的业务约束。
    # 3. 输出：返回签名约定的 bytes；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def read(self, amount: int = ...) -> bytes: ...


class AttachmentObjectClient(Protocol):
    # 1. 输入：调用方传入的 self、**kwargs。
    # 2. 逻辑：读取目标记录或配置，并遵守 AttachmentObjectClient 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def get_object(self, **kwargs: object) -> dict[str, object]: ...

    # 1. 输入：调用方传入的 self、**kwargs。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentObjectClient 所属的业务约束。
    # 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def put_object(self, **kwargs: object) -> object: ...


class Boto3AttachmentObjectClient:
    """Bounded S3-compatible client used only by the attachment safety Worker."""

    # 1. 输入：调用方传入的 self、endpoint_url、access_key_id、secret_access_key。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Boto3AttachmentObjectClient 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, *, endpoint_url: str, access_key_id: str, secret_access_key: str) -> None:
        import boto3  # type: ignore[import-untyped]
        from botocore.config import Config  # type: ignore[import-untyped]

        if not endpoint_url.startswith(("http://", "https://")):
            raise ValueError("attachment object endpoint must be explicit HTTP(S)")
        self._client: AttachmentObjectClient = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            config=Config(s3={"addressing_style": "path"}),
        )

    # 1. 输入：调用方传入的 self、**kwargs。
    # 2. 逻辑：读取目标记录或配置，并遵守 Boto3AttachmentObjectClient 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def get_object(self, **kwargs: object) -> dict[str, object]:
        return self._client.get_object(**kwargs)

    # 1. 输入：调用方传入的 self、**kwargs。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Boto3AttachmentObjectClient 所属的业务约束。
    # 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def put_object(self, **kwargs: object) -> object:
        return self._client.put_object(**kwargs)

    # 1. 输入：调用方传入的 cls。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Boto3AttachmentObjectClient 所属的业务约束。
    # 3. 输出：返回签名约定的 Boto3AttachmentObjectClient；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    @classmethod
    def from_environment(cls) -> Boto3AttachmentObjectClient:
        endpoint = os.environ.get("ATTACHMENT_PROCESSING_S3_ENDPOINT_URL", "")
        access_key = os.environ.get("ATTACHMENT_PROCESSING_S3_ACCESS_KEY_ID", "")
        secret = os.environ.get("ATTACHMENT_PROCESSING_S3_SECRET_ACCESS_KEY", "")
        if not endpoint or not access_key or not secret:
            raise ValueError("attachment processing S3 credentials are required")
        return cls(endpoint_url=endpoint, access_key_id=access_key, secret_access_key=secret)


class AttachmentWorkspaceUnavailable(RuntimeError):
    """The Worker cannot safely bridge one opaque object between its two allowed boundaries."""


class AttachmentProcessingWorkspace:
    """Read quarantined input, use a short-lived local CDR reference, then write a safe object.

    This adapter never exposes a public URL and accepts neither arbitrary S3 keys nor arbitrary
    local paths. Its caller already holds a claimed durable processing job.
    """

    # 1. 输入：调用方传入的 self、client、bucket、work_root。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingWorkspace 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, *, client: AttachmentObjectClient, bucket: str, work_root: Path) -> None:
        if not bucket.strip():
            raise ValueError("bucket is required")
        self._client = client
        self._bucket = bucket
        self._inbox = work_root / "inbox"
        self._outbox = work_root / "outbox"

    # 1. 输入：调用方传入的 self、raw_storage_ref。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingWorkspace 所属的业务约束。
    # 3. 输出：返回签名约定的 PreparedAttachmentInput；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def prepare_for_sanitizer(self, *, raw_storage_ref: str) -> PreparedAttachmentInput:
        if not _is_bounded_ref(raw_storage_ref, prefix="quarantine/"):
            raise AttachmentWorkspaceUnavailable("invalid_quarantine_object_reference")
        try:
            content = await asyncio.to_thread(self._read_object, raw_storage_ref)
            reference = _workspace_reference(raw_storage_ref)
            await asyncio.to_thread(self._write_input, reference, content)
            return PreparedAttachmentInput(sanitizer_input_ref=reference, content=content)
        except AttachmentWorkspaceUnavailable:
            raise
        except Exception as error:
            raise AttachmentWorkspaceUnavailable("quarantine_object_unavailable") from error

    # 1. 输入：调用方传入的 self、prepared。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingWorkspace 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_prepared(self, *, prepared: PreparedAttachmentInput) -> None:
        if not _is_bounded_ref(prepared.sanitizer_input_ref, prefix="attachment-input/"):
            return
        await asyncio.to_thread(self._unlink, self._inbox / prepared.sanitizer_input_ref)

    # 1. 输入：调用方传入的 self、job、sanitized_object_ref、expected_sha256。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingWorkspace 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def persist_sanitized(
        self,
        *,
        job: ClaimedProcessingJob,
        sanitized_object_ref: str,
        expected_sha256: str,
    ) -> str:
        if not _is_bounded_ref(sanitized_object_ref, prefix="sanitized/"):
            raise AttachmentWorkspaceUnavailable("invalid_sanitized_workspace_reference")
        if len(expected_sha256) != 64:
            raise AttachmentWorkspaceUnavailable("invalid_sanitized_checksum")
        source = self._outbox / sanitized_object_ref
        try:
            content = await asyncio.to_thread(_read_limited_file, source)
            if hashlib.sha256(content).hexdigest() != expected_sha256:
                raise AttachmentWorkspaceUnavailable("sanitized_checksum_mismatch")
            key = (
                f"safe/{job.tenant_id}/{job.case_id}/{job.attachment_id}/"
                f"{job.source_version_id}/document.pdf"
            )
            await asyncio.to_thread(
                self._client.put_object,
                Bucket=self._bucket,
                Key=key,
                Body=content,
                ContentType="application/pdf",
                Tagging="processing_state=sanitized",
            )
            return key
        except AttachmentWorkspaceUnavailable:
            raise
        except Exception as error:
            raise AttachmentWorkspaceUnavailable("sanitized_object_persistence_failed") from error
        finally:
            await asyncio.to_thread(self._unlink, source)

    # 1. 输入：调用方传入的 self、key。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingWorkspace 所属的业务约束。
    # 3. 输出：返回签名约定的 bytes；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def _read_object(self, key: str) -> bytes:
        response = self._client.get_object(Bucket=self._bucket, Key=key)
        body = cast(ObjectBody | None, response.get("Body"))
        if body is None:
            raise AttachmentWorkspaceUnavailable("quarantine_object_body_missing")
        content = body.read(MAX_ATTACHMENT_BYTES + 1)
        if not content or len(content) > MAX_ATTACHMENT_BYTES:
            raise AttachmentWorkspaceUnavailable("quarantine_object_size_invalid")
        return content

    # 1. 输入：调用方传入的 self、reference、content。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingWorkspace 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def _write_input(self, reference: str, content: bytes) -> None:
        target = self._inbox / reference
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    # 1. 输入：调用方传入的 path。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingWorkspace 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    @staticmethod
    def _unlink(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


# 1. 输入：调用方传入的 raw_storage_ref。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _workspace_reference(raw_storage_ref: str) -> str:
    return f"attachment-input/{hashlib.sha256(raw_storage_ref.encode('utf-8')).hexdigest()}.input"


# 1. 输入：调用方传入的 reference、prefix。
# 2. 逻辑：判断目标是否满足状态条件，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _is_bounded_ref(reference: str, *, prefix: str) -> bool:
    path = Path(reference)
    return (
        reference.startswith(prefix)
        and not path.is_absolute()
        and ".." not in path.parts
        and len(reference) <= 512
    )


# 1. 输入：调用方传入的 path。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bytes；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _read_limited_file(path: Path) -> bytes:
    if not path.is_file() or path.is_symlink():
        raise AttachmentWorkspaceUnavailable("sanitized_workspace_output_missing")
    content = path.read_bytes()
    if not content or len(content) > MAX_ATTACHMENT_BYTES:
        raise AttachmentWorkspaceUnavailable("sanitized_workspace_output_size_invalid")
    return content
