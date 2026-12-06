from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import (
    AttachmentProcessingJob,
    CaseAttachment,
    SourceChunk,
    SourcePage,
)
from apps.api.app.models.conversation import Case, OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.search_index import SearchIndexJob
from apps.api.app.models.security import Tenant
from apps.worker.worker.services.postgres_attachment_processing_ports import (
    AttachmentIndexConfiguration,
    PostgresAttachmentAuthorityPort,
)
from packages.file_safety.contracts import (
    FileKind,
    FileSignature,
    OcrPage,
    OcrResult,
    PageOcrQuality,
    SanitizationResult,
)
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.parent_child_chunker import ParentChildChunker, Tokenizer
from packages.ingestion.safe_document_parser import SafeDocumentParser
from packages.ingestion.untrusted_content import UntrustedContentConfig
from packages.schemas.attachment_types import ClaimedProcessingJob, ProcessingStage


class _Tokenizer(Tokenizer):
    identity = "test-tokenizer-v1"

    def count(self, text: str) -> int:
        return len(text.split())


@pytest.mark.asyncio
async def test_authority_persists_pages_chunks_and_index_delivery_in_one_transaction() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        now = datetime.now(UTC)
        async with factory.begin() as session:
            tenant = Tenant()
            session.add(tenant)
            await session.flush()
            case = Case(tenant_id=tenant.tenant_id)
            session.add(case)
            await session.flush()
            source = EvidenceSource(
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_kind="attachment",
                source_role="attachment",
                created_by_type="system",
            )
            session.add(source)
            await session.flush()
            version = EvidenceSourceVersion(
                tenant_id=tenant.tenant_id,
                source_id=source.source_id,
                version_number=1,
                raw_storage_ref="quarantine/test",
                original_checksum="a" * 64,
                processing_status="uploaded",
            )
            session.add(version)
            await session.flush()
            attachment = CaseAttachment(
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_id=source.source_id,
                pending_source_version_id=version.source_version_id,
                processing_status="uploaded",
                lifecycle_status="active",
                client_request_id=uuid4().hex,
            )
            session.add(attachment)
            await session.flush()
            job = AttachmentProcessingJob(
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                attachment_id=attachment.attachment_id,
                source_id=source.source_id,
                source_version_id=version.source_version_id,
                current_stage=ProcessingStage.MALWARE_SCAN.value,
                status="processing",
                lease_owner="worker",
                lease_token=uuid4(),
                lease_expires_at=now + timedelta(minutes=5),
                version=1,
            )
            session.add(job)
            await session.flush()
        claimed = ClaimedProcessingJob(
            processing_job_id=job.processing_job_id,
            tenant_id=tenant.tenant_id,
            case_id=case.case_id,
            attachment_id=attachment.attachment_id,
            source_version_id=version.source_version_id,
            current_stage=ProcessingStage.MALWARE_SCAN,
            lease_owner="worker",
            lease_token=job.lease_token,
            lease_expires_at=job.lease_expires_at,
            version=1,
        )
        parsed = SafeDocumentParser().parse(
            ocr_result=OcrResult(
                pages=(
                    OcrPage(
                        quality=PageOcrQuality(
                            page_number=1,
                            quality="normal",
                            engine="test",
                            engine_version="1",
                            preprocessing_config_version="prep-v1",
                            processing_manifest_ref="manifest://test",
                            processed_at=now,
                        ),
                        canonical_text="the account balance is ten dollars",
                    ),
                )
            ),
            expected_page_count=1,
            source_checksum="b" * 64,
            untrusted_content_config=UntrustedContentConfig(version="untrusted-v1", instruction_markers=()),
        )
        chunks = ParentChildChunker(tokenizer=_Tokenizer()).chunk(
            tenant_id=tenant.tenant_id,
            source_version_id=version.source_version_id,
            pages=parsed.pages,
            config=ChunkingConfig(
                tokenizer_identity="test-tokenizer-v1",
                parent_max_tokens=100,
                child_max_tokens=20,
                child_overlap_tokens=2,
                boundary_policy="paragraph",
                version="chunk-v1",
                search_projection_config_version="retrieval-v1",
            ),
        )
        await PostgresAttachmentAuthorityPort(
            sessions=factory,
            index_config=AttachmentIndexConfiguration(
                physical_collection="case_attachment_chunks_eval_v1",
                embedding_config_version="embedding-v1",
                retrieval_config_version="retrieval-v1",
                chunk_config_version="chunk-v1",
            ),
            processing_config_version="prep-v1",
        ).persist_pages_and_plan_index(
            job=claimed,
            document=parsed,
            chunks=chunks,
            sanitized=SanitizationResult(
                sanitized_object_ref="sanitized/in-workspace.pdf",
                input_sha256="a" * 64,
                output_sha256="b" * 64,
                page_count=1,
                manifest={},
            ),
            sanitized_storage_ref="safe/test.pdf",
            signature=FileSignature(kind=FileKind.TXT, detected_mime_type="text/plain"),
            original_checksum="a" * 64,
        )
        async with factory() as session:
            assert await session.scalar(select(func.count()).select_from(SourcePage)) == 1
            assert await session.scalar(select(func.count()).select_from(SourceChunk)) == 2
            assert await session.scalar(select(func.count()).select_from(SearchIndexJob)) == 2
            assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 1
    finally:
        await engine.dispose()
