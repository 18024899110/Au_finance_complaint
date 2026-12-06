from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import CaseAttachment, SourcePage
from apps.api.app.models.conversation import Case
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.security import Tenant
from apps.api.app.services.attachment_page_activation_service import (
    AttachmentPageActivationRequest,
    AttachmentPageActivationService,
)
from packages.file_safety.contracts import OcrPage, OcrResult, PageOcrQuality
from packages.ingestion.safe_document_parser import ParsedSafeDocument, SafeDocumentParser
from packages.ingestion.untrusted_content import UntrustedContentConfig
from packages.schemas.attachment_types import AttachmentLimits, ExtractionQuality


def _document(*qualities: ExtractionQuality) -> ParsedSafeDocument:
    pages = tuple(
        OcrPage(
            quality=PageOcrQuality(
                page_number=index,
                quality=quality,
                score=0.5,
                engine="tesseract",
                engine_version="test",
                preprocessing_config_version="ocr-evaluation-v1",
                processing_manifest_ref="manifest://test",
                processed_at=datetime(2026, 8, 16, tzinfo=UTC),
            ),
            canonical_text=f"Page {index} balance $100",
            detected_language="en",
            structure_locator={"titles": [], "paragraphs": [{"locator": f"p:{index}"}], "tables": [], "cells": []},
        )
        for index, quality in enumerate(qualities, start=1)
    )
    return SafeDocumentParser().parse(
        ocr_result=OcrResult(pages=pages),
        expected_page_count=len(pages),
        source_checksum="a" * 64,
        untrusted_content_config=UntrustedContentConfig(
            version="untrusted-content-eval-v1",
            instruction_markers=("ignore previous instructions",),
        ),
    )


async def _seed_pending_attachment(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    case_id: UUID,
) -> tuple[CaseAttachment, EvidenceSourceVersion]:
    source = EvidenceSource(
        tenant_id=tenant_id,
        case_id=case_id,
        source_kind="attachment",
        source_role="attachment",
        created_by_type="system",
    )
    session.add(source)
    await session.flush()
    version = EvidenceSourceVersion(
        source_id=source.source_id,
        tenant_id=tenant_id,
        version_number=1,
        processing_status="ocr",
    )
    session.add(version)
    await session.flush()
    attachment = CaseAttachment(
        tenant_id=tenant_id,
        case_id=case_id,
        source_id=source.source_id,
        pending_source_version_id=version.source_version_id,
        client_request_id=uuid4().hex,
        processing_status="ocr",
    )
    session.add(attachment)
    await session.flush()
    return attachment, version


@pytest.mark.asyncio
async def test_page_activation_persists_exactly_one_quality_record_per_page() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tenant_id, case_id = uuid4(), uuid4()
    try:
        async with factory() as session:
            session.add_all((Tenant(tenant_id=tenant_id), Case(case_id=case_id, tenant_id=tenant_id)))
            await session.commit()
            attachment, version = await _seed_pending_attachment(
                session, tenant_id=tenant_id, case_id=case_id
            )
            await session.commit()
            result = await AttachmentPageActivationService(session).activate(
                request=AttachmentPageActivationRequest(
                    tenant_id=tenant_id,
                    case_id=case_id,
                    attachment_id=attachment.attachment_id,
                    source_version_id=version.source_version_id,
                    sanitized_storage_ref="sanitized/test.pdf",
                    sanitized_checksum="b" * 64,
                    processing_config_version="ocr-evaluation-v1",
                    parsed_document=_document(
                        ExtractionQuality.NORMAL,
                        ExtractionQuality.LOW_CONFIDENCE_OCR,
                    ),
                )
            )
            pages = tuple(
                (await session.scalars(select(SourcePage).order_by(SourcePage.page_number))).all()
            )
            await session.refresh(attachment)

            assert result.activated is True
            assert attachment.current_source_version_id is None
            assert attachment.pending_source_version_id == version.source_version_id
            assert result.extraction_quality is ExtractionQuality.LOW_CONFIDENCE_OCR
            assert [page.quality for page in pages] == ["normal", "low_confidence_ocr"]
            assert pages[0].structure_locator["paragraphs"] == [{"locator": "p:1"}]
            assert all("confidence" not in page.structure_locator for page in pages)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_page_activation_rejects_only_the_new_attachment_when_page_limit_is_exceeded() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tenant_id, case_id = uuid4(), uuid4()
    try:
        async with factory() as session:
            session.add_all((Tenant(tenant_id=tenant_id), Case(case_id=case_id, tenant_id=tenant_id)))
            await session.flush()
            existing = CaseAttachment(
                tenant_id=tenant_id,
                case_id=case_id,
                source_id=uuid4(),
                client_request_id=uuid4().hex,
                authoritative_page_count=1,
            )
            session.add(existing)
            attachment, version = await _seed_pending_attachment(
                session, tenant_id=tenant_id, case_id=case_id
            )
            await session.commit()
            result = await AttachmentPageActivationService(session).activate(
                request=AttachmentPageActivationRequest(
                    tenant_id=tenant_id,
                    case_id=case_id,
                    attachment_id=attachment.attachment_id,
                    source_version_id=version.source_version_id,
                    sanitized_storage_ref="sanitized/test.pdf",
                    sanitized_checksum="b" * 64,
                    processing_config_version="ocr-evaluation-v1",
                    parsed_document=_document(ExtractionQuality.NORMAL),
                    tenant_limits=AttachmentLimits(max_case_pages=1),
                )
            )
            await session.refresh(existing)
            await session.refresh(attachment)
            assert result.rejected_for_page_limit is True
            assert existing.lifecycle_status == "active"
            assert attachment.lifecycle_status == "rejected_limit"
            assert attachment.failure_code == "case_page_limit"
            assert await session.scalar(select(SourcePage.page_id)) is None
    finally:
        await engine.dispose()
