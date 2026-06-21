"""
S3 / MinIO object storage client.

Wraps boto3 with config-driven endpoint selection:
  - Local dev: MinIO via S3_ENDPOINT_URL
  - Production: AWS S3 (no endpoint override)

Two buckets:
  - finops-documents   — knowledge base documents (PDFs, DOCX, TXT)
  - finops-attachments — case evidence files uploaded by customers/operators

All storage paths follow the convention:
  {tenant_id}/{document_id}/{version_id}/{original_filename}
  {tenant_id}/attachments/{case_id}/{attachment_id}/{filename}
"""
import hashlib
import io
import os
from typing import IO

import boto3
import structlog
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import get_settings

logger = structlog.get_logger(__name__)


def _make_client():
    settings = get_settings()
    kwargs = {
        "region_name": settings.aws_region,
        "config": Config(
            retries={"max_attempts": 3, "mode": "adaptive"},
            signature_version="s3v4",
        ),
    }
    if settings.aws_access_key_id:
        kwargs["aws_access_key_id"] = settings.aws_access_key_id
    if settings.aws_secret_access_key:
        kwargs["aws_secret_access_key"] = settings.aws_secret_access_key
    if settings.s3_endpoint_url:
        # MinIO / LocalStack override
        kwargs["endpoint_url"] = settings.s3_endpoint_url

    return boto3.client("s3", **kwargs)


class S3Client:
    """
    Thin synchronous S3/MinIO wrapper used from sync Celery tasks.

    The API service uses async wrappers (run_in_executor) where needed.
    For the ingestion worker, synchronous boto3 is simpler and correct.
    """

    def __init__(self) -> None:
        self._client = _make_client()
        settings = get_settings()
        self.bucket_documents = settings.s3_bucket_documents
        self.bucket_attachments = settings.s3_bucket_attachments

    def upload_document(
        self,
        file_obj: IO[bytes],
        tenant_id: str,
        document_id: str,
        version_id: str,
        filename: str,
        content_type: str,
    ) -> tuple[str, str]:
        """
        Upload a knowledge base document.
        Returns (storage_path, sha256_checksum).
        """
        storage_path = f"{tenant_id}/{document_id}/{version_id}/{filename}"
        data = file_obj.read()
        checksum = hashlib.sha256(data).hexdigest()

        self._client.put_object(
            Bucket=self.bucket_documents,
            Key=storage_path,
            Body=data,
            ContentType=content_type,
            Metadata={
                "tenant-id": tenant_id,
                "document-id": document_id,
                "version-id": version_id,
                "checksum": checksum,
            },
        )
        logger.info(
            "s3_document_uploaded",
            path=storage_path,
            size_bytes=len(data),
            bucket=self.bucket_documents,
        )
        return storage_path, checksum

    def upload_attachment(
        self,
        file_obj: IO[bytes],
        tenant_id: str,
        case_id: str,
        attachment_id: str,
        filename: str,
        content_type: str,
    ) -> tuple[str, str]:
        """
        Upload a case evidence attachment.
        Returns (storage_path, sha256_checksum).
        """
        storage_path = f"{tenant_id}/attachments/{case_id}/{attachment_id}/{filename}"
        data = file_obj.read()
        checksum = hashlib.sha256(data).hexdigest()

        self._client.put_object(
            Bucket=self.bucket_attachments,
            Key=storage_path,
            Body=data,
            ContentType=content_type,
            Metadata={
                "tenant-id": tenant_id,
                "case-id": case_id,
                "attachment-id": attachment_id,
            },
        )
        logger.info(
            "s3_attachment_uploaded",
            path=storage_path,
            size_bytes=len(data),
            bucket=self.bucket_attachments,
        )
        return storage_path, checksum

    def download_document(self, storage_path: str) -> bytes:
        """Download document bytes for the ingestion pipeline."""
        response = self._client.get_object(
            Bucket=self.bucket_documents,
            Key=storage_path,
        )
        data: bytes = response["Body"].read()
        logger.debug("s3_document_downloaded", path=storage_path, size_bytes=len(data))
        return data

    def get_presigned_url(
        self,
        storage_path: str,
        bucket: str | None = None,
        expiry_seconds: int = 3600,
    ) -> str:
        """
        Generate a pre-signed download URL for direct browser download.
        Used by the evidence panel to let reviewers read source documents.
        """
        bucket = bucket or self.bucket_documents
        url: str = self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": storage_path},
            ExpiresIn=expiry_seconds,
        )
        return url

    def ensure_buckets_exist(self) -> None:
        """Create buckets if they don't exist (local dev / MinIO only)."""
        for bucket in (self.bucket_documents, self.bucket_attachments):
            try:
                self._client.head_bucket(Bucket=bucket)
            except ClientError as e:
                if e.response["Error"]["Code"] in ("404", "NoSuchBucket"):
                    self._client.create_bucket(Bucket=bucket)
                    logger.info("s3_bucket_created", bucket=bucket)
                else:
                    raise
