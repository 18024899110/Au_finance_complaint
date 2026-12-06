from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from uuid import uuid4

import boto3
import pytest
from botocore.config import Config

from apps.api.app.config import Settings
from apps.api.app.services.attachment_object_service import AttachmentObjectService
from apps.api.app.storage.s3_quarantine_object_store import S3QuarantineObjectStore

RUN_INTEGRATION = os.environ.get("RUN_MINIO_INTEGRATION") == "1"


async def chunks(*values: bytes) -> AsyncIterator[bytes]:
    for value in values:
        yield value


@pytest.mark.minio_integration
@pytest.mark.skipif(not RUN_INTEGRATION, reason="RUN_MINIO_INTEGRATION=1 is required")
async def test_application_account_writes_committed_quarantine_object() -> None:
    settings = Settings()
    store = S3QuarantineObjectStore.from_settings(settings)
    attachment_id, version_id = uuid4(), uuid4()
    result = await AttachmentObjectService(store).stream_to_quarantine(
        tenant_id=uuid4(),
        case_id=uuid4(),
        attachment_id=attachment_id,
        source_version_id=version_id,
        content=chunks(b"minio", b" integration"),
        max_bytes=100,
    )
    await store.mark_upload_committed(key=result.storage_key)
    client = boto3.client(
        "s3",
        endpoint_url=settings.application_s3_endpoint_url,
        aws_access_key_id=settings.application_s3_access_key_id,
        aws_secret_access_key=settings.application_s3_secret_access_key.get_secret_value()
        if settings.application_s3_secret_access_key
        else None,
        config=Config(s3={"addressing_style": "path"}),
    )
    try:
        response = await asyncio.to_thread(
            client.get_object,
            Bucket=settings.application_s3_bucket,
            Key=result.storage_key,
        )
        assert response["Body"].read() == b"minio integration"
    finally:
        await asyncio.to_thread(
            client.delete_object,
            Bucket=settings.application_s3_bucket,
            Key=result.storage_key,
        )
