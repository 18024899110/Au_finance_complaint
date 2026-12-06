"""S3-compatible, bounded multipart storage for quarantined attachments."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Protocol, cast

import boto3  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]

from apps.api.app.config import Settings
from apps.api.app.services.attachment_object_service import QuarantineObjectWriter

MIN_MULTIPART_PART_BYTES = 5 * 1024 * 1024
DEFAULT_MULTIPART_PART_BYTES = 8 * 1024 * 1024


class S3MultipartClient(Protocol):
    def create_multipart_upload(self, **kwargs: object) -> Mapping[str, object]: ...

    def upload_part(self, **kwargs: object) -> Mapping[str, object]: ...

    def complete_multipart_upload(self, **kwargs: object) -> object: ...

    def abort_multipart_upload(self, **kwargs: object) -> object: ...

    def put_object_tagging(self, **kwargs: object) -> object: ...


class S3QuarantineObjectStore:
    """Stores originals under opaque keys and never issues a public object URL."""

    def __init__(
        self,
        *,
        client: S3MultipartClient,
        bucket: str,
        part_size_bytes: int = DEFAULT_MULTIPART_PART_BYTES,
    ) -> None:
        if not bucket:
            raise ValueError("bucket is required")
        if part_size_bytes < MIN_MULTIPART_PART_BYTES:
            raise ValueError("part_size_bytes is below the S3 multipart minimum")
        self._client = client
        self._bucket = bucket
        self._part_size_bytes = part_size_bytes

    @classmethod
    def from_settings(cls, settings: Settings) -> S3QuarantineObjectStore:
        if (
            not settings.application_s3_endpoint_url
            or not settings.application_s3_access_key_id
            or not settings.application_s3_secret_access_key
        ):
            raise RuntimeError("Application S3 credentials are not configured")
        client = cast(
            S3MultipartClient,
            boto3.client(
                "s3",
                endpoint_url=settings.application_s3_endpoint_url,
                aws_access_key_id=settings.application_s3_access_key_id,
                aws_secret_access_key=settings.application_s3_secret_access_key.get_secret_value(),
                config=Config(s3={"addressing_style": "path"}),
            ),
        )
        return cls(client=client, bucket=settings.application_s3_bucket)

    async def open_quarantine_writer(self, *, key: str) -> QuarantineObjectWriter:
        response = await asyncio.to_thread(
            self._client.create_multipart_upload,
            Bucket=self._bucket,
            Key=key,
            Tagging="admission_state=uncommitted",
        )
        upload_id = response.get("UploadId")
        if not isinstance(upload_id, str) or not upload_id:
            raise RuntimeError("S3 did not return a multipart upload ID")
        return _S3MultipartWriter(
            client=self._client,
            bucket=self._bucket,
            key=key,
            upload_id=upload_id,
            part_size_bytes=self._part_size_bytes,
        )

    async def mark_upload_committed(self, *, key: str) -> None:
        await asyncio.to_thread(
            self._client.put_object_tagging,
            Bucket=self._bucket,
            Key=key,
            Tagging={"TagSet": [{"Key": "admission_state", "Value": "committed"}]},
        )


class _S3MultipartWriter:
    def __init__(
        self,
        *,
        client: S3MultipartClient,
        bucket: str,
        key: str,
        upload_id: str,
        part_size_bytes: int,
    ) -> None:
        self._client = client
        self._bucket = bucket
        self._key = key
        self._upload_id = upload_id
        self._part_size_bytes = part_size_bytes
        self._buffer = bytearray()
        self._parts: list[dict[str, object]] = []
        self._completed = False
        self._aborted = False

    async def write(self, chunk: bytes) -> None:
        self._assert_writable()
        self._buffer.extend(chunk)
        while len(self._buffer) >= self._part_size_bytes:
            await self._upload_buffer_part(self._part_size_bytes)

    async def complete(self) -> None:
        self._assert_writable()
        if self._buffer:
            await self._upload_buffer_part(len(self._buffer))
        if not self._parts:
            raise RuntimeError("Cannot complete an empty multipart upload")
        await asyncio.to_thread(
            self._client.complete_multipart_upload,
            Bucket=self._bucket,
            Key=self._key,
            UploadId=self._upload_id,
            MultipartUpload={"Parts": self._parts},
        )
        self._completed = True

    async def abort(self) -> None:
        if self._completed or self._aborted:
            return
        self._aborted = True
        await asyncio.to_thread(
            self._client.abort_multipart_upload,
            Bucket=self._bucket,
            Key=self._key,
            UploadId=self._upload_id,
        )

    async def _upload_buffer_part(self, size: int) -> None:
        body = bytes(self._buffer[:size])
        del self._buffer[:size]
        part_number = len(self._parts) + 1
        response = await asyncio.to_thread(
            self._client.upload_part,
            Bucket=self._bucket,
            Key=self._key,
            UploadId=self._upload_id,
            PartNumber=part_number,
            Body=body,
        )
        etag = response.get("ETag")
        if not isinstance(etag, str) or not etag:
            raise RuntimeError("S3 did not return a multipart part ETag")
        self._parts.append({"ETag": etag, "PartNumber": part_number})

    def _assert_writable(self) -> None:
        if self._completed:
            raise RuntimeError("Multipart upload is already completed")
        if self._aborted:
            raise RuntimeError("Multipart upload is already aborted")
