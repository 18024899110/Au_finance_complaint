from datetime import UTC, datetime
from uuid import uuid4

from packages.file_safety.contracts import PageOcrQuality
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.page_models import CanonicalPage
from packages.ingestion.parent_child_chunker import ParentChildChunker
from packages.schemas.attachment_types import ExtractionQuality


class _WhitespaceTokenizer:
    identity = "whitespace-v1"

    def count(self, text: str) -> int:
        return len(text.split())


def _page(*, quality: ExtractionQuality) -> CanonicalPage:
    return CanonicalPage.from_ocr(
        source_checksum="a" * 64,
        quality=PageOcrQuality(
            page_number=1,
            quality=quality,
            score=None,
            engine="tesseract",
            engine_version="test",
            preprocessing_config_version="ocr-eval-v1",
            processing_manifest_ref="manifest://test",
            processed_at=datetime(2026, 8, 17, tzinfo=UTC),
        ),
        canonical_text="Heading\nFirst paragraph has important facts.\nSecond paragraph keeps context.",
        detected_language="en",
        structure_locator={"titles": [{"locator": "h:1"}], "paragraphs": [], "tables": [], "cells": []},
    )


def test_chunker_builds_parent_child_records_with_source_quality_and_stable_ids() -> None:
    config = ChunkingConfig(
        tokenizer_identity="whitespace-v1",
        parent_max_tokens=20,
        child_max_tokens=4,
        child_overlap_tokens=1,
        boundary_policy="structure_aware_v1",
        version="chunking-eval-v1",
        search_projection_config_version="projection-v1",
    )
    chunker = ParentChildChunker(tokenizer=_WhitespaceTokenizer())
    tenant_id, source_version_id = uuid4(), uuid4()

    first = chunker.chunk(
        tenant_id=tenant_id,
        source_version_id=source_version_id,
        pages=(_page(quality=ExtractionQuality.LOW_CONFIDENCE_OCR),),
        config=config,
    )
    second = chunker.chunk(
        tenant_id=tenant_id,
        source_version_id=source_version_id,
        pages=(_page(quality=ExtractionQuality.LOW_CONFIDENCE_OCR),),
        config=config,
    )

    assert first.parents and first.children
    assert [chunk.chunk_id for chunk in first.parents] == [chunk.chunk_id for chunk in second.parents]
    assert [chunk.chunk_id for chunk in first.children] == [chunk.chunk_id for chunk in second.children]
    assert all(chunk.extraction_quality is ExtractionQuality.LOW_CONFIDENCE_OCR for chunk in first.parents)
    assert all(chunk.parent_chunk_id in {parent.chunk_id for parent in first.parents} for chunk in first.children)
    assert all(chunk.token_count <= config.child_max_tokens for chunk in first.children)


def test_chunker_rejects_a_tokenizer_that_does_not_match_the_versioned_config() -> None:
    config = ChunkingConfig(
        tokenizer_identity="different-tokenizer",
        parent_max_tokens=20,
        child_max_tokens=4,
        child_overlap_tokens=1,
        boundary_policy="structure_aware_v1",
        version="chunking-eval-v1",
        search_projection_config_version="projection-v1",
    )

    try:
        ParentChildChunker(tokenizer=_WhitespaceTokenizer()).chunk(
            tenant_id=uuid4(),
            source_version_id=uuid4(),
            pages=(_page(quality=ExtractionQuality.NORMAL),),
            config=config,
        )
    except ValueError as error:
        assert "tokenizer" in str(error)
    else:
        raise AssertionError("mismatched tokenizer must be rejected")
