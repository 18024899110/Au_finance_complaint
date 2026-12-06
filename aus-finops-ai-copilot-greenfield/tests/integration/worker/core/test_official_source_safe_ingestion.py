from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.attachment import SourceChunk, SourceChunkRelation, SourcePage
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.official_source import OfficialSnapshot, OfficialSourceAllowlist
from apps.worker.worker.policy.official_ingestion import (
    OfficialSnapshotApplicability,
    OfficialSourceIngestionConfig,
    OfficialSourceSafeIngestionAdapter,
    SafeOfficialDocument,
)
from apps.worker.worker.policy.sync_runner import (
    OfficialSyncLease,
    OfficialSyncProcessingOutcome,
)
from packages.file_safety.contracts import PageOcrQuality
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.page_models import CanonicalPage
from packages.ingestion.parent_child_chunker import ParentChildChunker
from packages.ingestion.safe_document_parser import ParsedSafeDocument
from packages.policy_sources.contracts import ApprovedOfficialSource, OfficialFetchResult
from packages.schemas.attachment_types import ExtractionQuality

NOW = datetime(2026, 8, 17, tzinfo=UTC)


class _Tokenizer:
    identity = "test-tokenizer-v1"

    def count(self, text: str) -> int:
        return len(text.split())


@dataclass
class _SafetyPipeline:
    document: SafeOfficialDocument
    discarded_quarantine: list[UUID]
    discarded_sanitized: list[str]

    async def safely_process(self, **_: object) -> SafeOfficialDocument:
        return self.document

    async def discard_quarantine(self, *, body_stream_ref: UUID) -> None:
        self.discarded_quarantine.append(body_stream_ref)

    async def discard_sanitized(self, *, document: SafeOfficialDocument) -> None:
        self.discarded_sanitized.append(document.sanitized_storage_ref)


class _Metadata:
    async def resolve(self, **_: object) -> OfficialSnapshotApplicability:
        return OfficialSnapshotApplicability(effective_from=date(2026, 8, 1))


class _Registrar:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def register_changed_snapshot(self, **kwargs: object) -> None:
        self.calls.append(kwargs)


def _document(*, quality: ExtractionQuality = ExtractionQuality.NORMAL) -> SafeOfficialDocument:
    checksum = "a" * 64
    page = CanonicalPage.from_ocr(
        source_checksum=checksum,
        quality=PageOcrQuality(
            page_number=1,
            quality=quality,
            score=0.2 if quality is ExtractionQuality.LOW_CONFIDENCE_OCR else None,
            engine="ocr-engine",
            engine_version="1",
            preprocessing_config_version="preprocessing-v1",
            processing_manifest_ref="manifest-opaque",
            processed_at=NOW,
        ),
        canonical_text="Official policy text with searchable content.",
        detected_language="en",
        structure_locator={"page": 1, "paragraphs": ["p-1"]},
    )
    return SafeOfficialDocument(
        original_checksum="b" * 64,
        sanitized_storage_ref="sanitized-opaque-ref",
        sanitized_checksum=checksum,
        detected_mime_type="application/pdf",
        processing_config_version="preprocessing-v1",
        parsed_document=ParsedSafeDocument(
            pages=(page,),
            untrusted_content_findings=(),
            untrusted_content_config_version="untrusted-v1",
        ),
    )


def _config() -> OfficialSourceIngestionConfig:
    return OfficialSourceIngestionConfig(
        chunking=ChunkingConfig(
            tokenizer_identity=_Tokenizer.identity,
            parent_max_tokens=16,
            child_max_tokens=8,
            child_overlap_tokens=1,
            boundary_policy="section",
            version="chunks-v1",
            search_projection_config_version="search-v1",
        )
    )


async def _seed(session: AsyncSession) -> tuple[ApprovedOfficialSource, OfficialSyncLease]:
    source_id = uuid4()
    config_id = uuid4()
    session.add(
        OfficialSourceAllowlist(
            source_id=source_id,
            authority="ASIC",
            jurisdiction="AU",
            lifecycle_status="active",
            current_allowlist_version_id=config_id,
            version=1,
        )
    )
    await session.commit()
    source = ApprovedOfficialSource(
        source_id=source_id,
        config_version=str(config_id),
        https_origin="https://www.asic.gov.au",
        path_prefixes=("/policy",),
        entrypoint_url="https://www.asic.gov.au/policy/current.pdf",
        expected_content_types=("application/pdf",),
    )
    return source, OfficialSyncLease(
        sync_job_id=uuid4(),
        source_id=source_id,
        source_config_version=str(config_id),
        lease_owner="worker",
        lease_token=uuid4(),
        lease_expires_at=NOW + timedelta(minutes=1),
        attempt_number=1,
        version=1,
    )


def _fetched() -> OfficialFetchResult:
    return OfficialFetchResult(
        final_url="https://www.asic.gov.au/policy/current.pdf",
        status_code=200,
        content_type="application/pdf",
        body_stream_ref=uuid4(),
        not_modified=False,
        content_length=10,
    )


@pytest.mark.asyncio
async def test_safe_official_document_is_platform_scoped_and_waits_for_manual_snapshot_review(
    session: AsyncSession,
) -> None:
    source, lease = await _seed(session)
    pipeline = _SafetyPipeline(_document(quality=ExtractionQuality.LOW_CONFIDENCE_OCR), [], [])
    adapter = OfficialSourceSafeIngestionAdapter(
        session=session,
        safety_pipeline=pipeline,
        chunker=ParentChildChunker(tokenizer=_Tokenizer()),
        snapshot_metadata=_Metadata(),
        config=_config(),
    )

    result = await adapter.process_fetched(
        lease=lease, source=source, fetched=_fetched(), is_cancelled=lambda: _false()
    )

    assert result.outcome is OfficialSyncProcessingOutcome.COMPLETED
    version = await session.scalar(select(EvidenceSourceVersion))
    evidence_source = await session.scalar(select(EvidenceSource))
    page = await session.scalar(select(SourcePage))
    chunks = (await session.scalars(select(SourceChunk))).all()
    relations = (await session.scalars(select(SourceChunkRelation))).all()
    assert version is not None and evidence_source is not None and page is not None
    assert evidence_source.scope_kind == "platform"
    assert evidence_source.tenant_id is None and evidence_source.case_id is None
    assert version.scope_kind == "platform" and version.tenant_id is None
    assert version.processing_status == "ready_with_warning"
    assert page.quality == ExtractionQuality.LOW_CONFIDENCE_OCR.value
    assert all(chunk.scope_kind == "platform" and chunk.tenant_id is None for chunk in chunks)
    assert all(chunk.extraction_quality == ExtractionQuality.LOW_CONFIDENCE_OCR.value for chunk in chunks)
    assert len(relations) == len([chunk for chunk in chunks if chunk.chunk_kind == "child"])
    snapshot = await session.scalar(select(OfficialSnapshot))
    assert snapshot is not None
    assert snapshot.source_version_id == version.source_version_id
    assert snapshot.approval_status == "not_submitted"
    assert snapshot.activation_status == "pending_review"


@pytest.mark.asyncio
async def test_duplicate_content_reuses_complete_projection_without_registering_second_snapshot(
    session: AsyncSession,
) -> None:
    source, lease = await _seed(session)
    pipeline = _SafetyPipeline(_document(), [], [])
    adapter = OfficialSourceSafeIngestionAdapter(
        session=session,
        safety_pipeline=pipeline,
        chunker=ParentChildChunker(tokenizer=_Tokenizer()),
        snapshot_metadata=_Metadata(),
        config=_config(),
    )

    assert (
        await adapter.process_fetched(
            lease=lease, source=source, fetched=_fetched(), is_cancelled=lambda: _false()
        )
    ).outcome is OfficialSyncProcessingOutcome.COMPLETED
    assert (
        await adapter.process_fetched(
            lease=lease, source=source, fetched=_fetched(), is_cancelled=lambda: _false()
        )
    ).outcome is OfficialSyncProcessingOutcome.COMPLETED

    assert await session.scalar(select(func.count()).select_from(EvidenceSourceVersion)) == 1
    assert await session.scalar(select(func.count()).select_from(SourcePage)) == 1
    assert await session.scalar(select(func.count()).select_from(SourceChunk)) > 0
    assert await session.scalar(select(func.count()).select_from(OfficialSnapshot)) == 1


@pytest.mark.asyncio
async def test_cancellation_after_safe_processing_discards_temporary_artifacts_and_blocks_finalization(
    session: AsyncSession,
) -> None:
    source, lease = await _seed(session)
    pipeline = _SafetyPipeline(_document(), [], [])
    registrar = _Registrar()
    adapter = OfficialSourceSafeIngestionAdapter(
        session=session,
        safety_pipeline=pipeline,
        chunker=ParentChildChunker(tokenizer=_Tokenizer()),
        snapshot_metadata=_Metadata(),
        config=_config(),
        snapshot_service=registrar,
    )
    fetched = _fetched()

    result = await adapter.process_fetched(
        lease=lease, source=source, fetched=fetched, is_cancelled=lambda: _true()
    )

    assert result.outcome is OfficialSyncProcessingOutcome.CANCELLED
    assert pipeline.discarded_quarantine == [fetched.body_stream_ref]
    assert pipeline.discarded_sanitized == []
    assert await session.scalar(select(func.count()).select_from(EvidenceSourceVersion)) == 0
    assert registrar.calls == []


async def _false() -> bool:
    return False


async def _true() -> bool:
    return True
