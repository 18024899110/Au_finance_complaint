"""Candidate-specific re-chunking of reviewed Retrieval source windows."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from uuid import UUID

from packages.file_safety.contracts import PageOcrQuality
from packages.goldset.retrieval.corpus import RetrievalCorpus, RetrievalCorpusRecord
from packages.goldset.retrieval.source_windows import SourceWindowBundle
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.page_models import CanonicalPage
from packages.ingestion.parent_child_chunker import ChunkSet, ParentChildChunker
from packages.schemas.attachment_types import ExtractionQuality
from packages.schemas.retrieval_types import RetrievalDomain


class WhitespaceTokenizer:
    identity = "whitespace-v1"

    def count(self, text: str) -> int:
        return len(text.split())


def rechunk_source_windows(
    bundle: SourceWindowBundle,
    *,
    parent_max_tokens: int,
    child_max_tokens: int,
    child_overlap_tokens: int,
) -> dict[str, ChunkSet]:
    """Build deterministic parent/child chunks for each source window."""
    config = ChunkingConfig(
        tokenizer_identity=WhitespaceTokenizer.identity,
        parent_max_tokens=parent_max_tokens,
        child_max_tokens=child_max_tokens,
        child_overlap_tokens=child_overlap_tokens,
        boundary_policy="paragraph_then_whitespace",
        version=f"plan01-window-{parent_max_tokens}-{child_max_tokens}-{child_overlap_tokens}",
        search_projection_config_version="search-text-v1",
    )
    chunker = ParentChildChunker(tokenizer=WhitespaceTokenizer())
    now = datetime.now(UTC)
    result: dict[str, ChunkSet] = {}
    for window in bundle.source_windows:
        page = CanonicalPage.from_ocr(
            source_checksum=window.source_file_sha256,
            quality=PageOcrQuality(
                page_number=1,
                quality=ExtractionQuality.NORMAL,
                score=None,
                engine="evaluation-source-window",
                engine_version="v1",
                preprocessing_config_version="none",
                processing_manifest_ref=f"retrieval-source-windows@{bundle.version}",
                processed_at=now,
            ),
            canonical_text=window.chunking_text,
            detected_language="en",
            structure_locator=window.locator,
        )
        result[window.example_id] = chunker.chunk_platform(
            source_id=UUID(window.source_id),
            source_version_id=UUID(window.source_version_id),
            pages=(page,),
            config=config,
        )
    return result


def candidate_corpus_from_windows(
    bundle: SourceWindowBundle,
    *,
    parent_max_tokens: int,
    child_max_tokens: int,
    child_overlap_tokens: int,
) -> RetrievalCorpus:
    """Materialize candidate chunks as an isolated, evaluation-only corpus."""
    chunk_sets = rechunk_source_windows(
        bundle,
        parent_max_tokens=parent_max_tokens,
        child_max_tokens=child_max_tokens,
        child_overlap_tokens=child_overlap_tokens,
    )
    windows = {window.example_id: window for window in bundle.source_windows}
    records: list[RetrievalCorpusRecord] = []
    for example_id, chunk_set in chunk_sets.items():
        window = windows[example_id]
        for child in chunk_set.children:
            records.append(
                RetrievalCorpusRecord(
                    entity_id=f"eval-v7-{example_id}-{child.chunk_id}",
                    child_chunk_id=child.chunk_id,
                    parent_chunk_id=child.parent_chunk_id,
                    source_id=UUID(window.source_id),
                    source_version_id=UUID(window.source_version_id),
                    domain=_domain_for_example(example_id),
                    tenant_id=UUID(window.tenant_id) if window.tenant_id else None,
                    case_id=UUID(window.case_id) if window.case_id else None,
                    coverage_labels=frozenset(window.coverage_labels),
                    content_hash=hashlib.sha256(child.canonical_text.encode("utf-8")).hexdigest(),
                    canonical_text=child.canonical_text,
                    search_text=child.search_text,
                    lifecycle_status="active",
                    approval_status="approved",
                    activation_status="active",
                    index_visibility="searchable",
                    effective_from="2025-01-01",
                )
            )
    records_bytes = "".join(record.model_dump_json() + "\n" for record in records).encode("utf-8")
    digest = hashlib.sha256(records_bytes).hexdigest()
    return RetrievalCorpus(
        corpus_id=f"retrieval-candidate-v7-{parent_max_tokens}-{child_max_tokens}-{child_overlap_tokens}",
        version="v7-context",
        records_hash=digest,
        manifest_hash=digest,
        records=tuple(records),
    )


def _domain_for_example(example_id: str) -> RetrievalDomain:
    if example_id == "synthetic-capacity-attachment":
        return RetrievalDomain.CASE_ATTACHMENT
    if example_id.startswith("synthetic-"):
        return RetrievalDomain.TENANT_POLICY
    return RetrievalDomain.OFFICIAL_POLICY
