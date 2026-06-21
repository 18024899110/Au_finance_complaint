"""
Retrieval service — hybrid search over the knowledge base.

Pipeline:
  1. Embed query         — text-embedding-3-small via OpenAI
  2. Vector search       — pgvector HNSW cosine similarity (top-K)
  3. Keyword search      — pg_trgm trigram similarity (top-K)
  4. Reciprocal Rank Fusion — merge and rerank both result sets
  5. Log retrieval       — persist RetrievalLog for audit + eval
  6. Return EvidenceChunks — with scores for frontend display

Hybrid retrieval with RRF consistently outperforms pure vector search
on domain-specific regulatory text (policies, product terms) where
exact clause numbers and defined terms matter as much as semantics.

Phase 6: get_citations() will be fully implemented with claim verification.
"""
import asyncio
import time
import uuid
from collections import defaultdict

import structlog
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chunk import Chunk
from app.models.retrieval import RetrievalLog
from app.repositories.document_repository import ChunkRepository
from app.repositories.citation_repository import CitationRepository
from app.schemas.retrieval import EvidenceChunk, RetrievalResponse, CitationResponse

logger = structlog.get_logger(__name__)

# RRF constant — higher value reduces sensitivity to top rankings
_RRF_K = 60


class RetrievalService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.chunk_repo = ChunkRepository(session)
        self.citation_repo = CitationRepository(session)

    async def search(
        self,
        query: str,
        tenant_id: str,
        user_id: str,
        document_types: list[str] | None = None,
        product_area: str | None = None,
        top_k: int = 10,
        case_id: uuid.UUID | None = None,
        run_id: uuid.UUID | None = None,
        sensitivity_levels: list[str] | None = None,
    ) -> RetrievalResponse:
        """
        Hybrid retrieval with Reciprocal Rank Fusion.

        Runs vector search and keyword search concurrently,
        merges results with RRF, returns top_k reranked chunks.
        All queries are persisted to retrieval_logs for audit.
        """
        tenant_uuid = uuid.UUID(tenant_id)
        t_start = time.monotonic()

        # ── Step 1: Embed the query ────────────────────────────────────────────
        query_embedding = await asyncio.get_event_loop().run_in_executor(
            None,
            self._embed_query_sync,
            query,
        )

        # ── Step 2: Run vector + keyword search concurrently ──────────────────
        vector_results, keyword_results = await asyncio.gather(
            self.chunk_repo.vector_search(
                embedding=query_embedding,
                tenant_id=tenant_uuid,
                document_types=document_types,
                product_area=product_area,
                top_k=top_k * 2,  # retrieve more, then fuse
                sensitivity_levels=sensitivity_levels,
            ),
            self.chunk_repo.keyword_search(
                query=query,
                tenant_id=tenant_uuid,
                document_types=document_types,
                product_area=product_area,
                top_k=top_k * 2,
                sensitivity_levels=sensitivity_levels,
            ),
        )

        # ── Step 3: Reciprocal Rank Fusion ────────────────────────────────────
        fused = _reciprocal_rank_fusion(
            vector_results=vector_results,   # (chunk, cosine_distance)
            keyword_results=keyword_results, # (chunk, similarity_score)
            top_k=top_k,
        )

        latency_ms = int((time.monotonic() - t_start) * 1000)

        # ── Step 4: Persist retrieval log ─────────────────────────────────────
        log = RetrievalLog(
            tenant_id=tenant_uuid,
            case_id=case_id,
            run_id=run_id,
            user_id=uuid.UUID(user_id) if user_id else None,
            query=query,
            document_types_filter=document_types,
            product_area_filter=product_area,
            top_k_requested=top_k,
            returned_chunk_ids=[chunk.chunk_id for chunk, _ in fused],
            vector_scores={
                str(chunk.chunk_id): round(1.0 - dist, 4)
                for chunk, dist in vector_results
            },
            rerank_scores={
                str(chunk.chunk_id): round(score, 4)
                for chunk, score in fused
            },
            latency_ms=latency_ms,
        )
        self.session.add(log)
        await self.session.flush()

        logger.info(
            "retrieval_complete",
            query_preview=query[:80],
            vector_hits=len(vector_results),
            keyword_hits=len(keyword_results),
            fused_hits=len(fused),
            latency_ms=latency_ms,
            tenant_id=tenant_id,
        )

        chunks = [
            _to_evidence_chunk(chunk, score)
            for chunk, score in fused
        ]

        return RetrievalResponse(
            query=query,
            chunks=chunks,
            retrieval_log_id=log.log_id,
            latency_ms=latency_ms,
        )

    async def get_citations(
        self,
        case_id: uuid.UUID,
        draft_id: uuid.UUID | None,
        tenant_id: str,
    ) -> list[CitationResponse]:
        """
        Return all citations for a case draft with verification status.

        Citations were written by the LangGraph finalise node during workflow
        execution. Each record carries:
        - The source chunk and document it came from
        - The claim text it supports in the draft
        - support_type: direct | partial | inferred | unsupported
        - verified: True when keyword overlap confirmed the claim is grounded

        Tenant isolation is enforced via the case_id → cases.tenant_id FK.
        """
        tenant_uuid = uuid.UUID(tenant_id)
        citations = await self.citation_repo.list_for_case(
            case_id=case_id,
            tenant_id=tenant_uuid,
            draft_id=draft_id,
        )

        logger.info(
            "citations_retrieved",
            case_id=str(case_id),
            draft_id=str(draft_id) if draft_id else None,
            count=len(citations),
        )

        return [
            CitationResponse(
                citation_id=c.citation_id,
                case_id=c.case_id,
                draft_id=c.draft_id,
                chunk_id=c.chunk_id,
                claim_text=c.claim_text,
                source_document_title=c.source_document_title,
                source_section=c.source_section,
                support_type=c.support_type,
                verified=c.verified,
                created_at=c.created_at,
            )
            for c in citations
        ]

    # ── Private ───────────────────────────────────────────────────────────────

    def _embed_query_sync(self, query: str) -> list[float]:
        """Synchronous embedding call — run in executor from async context."""
        import os
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OPENAI_API_KEY is not configured; knowledge-base retrieval is unavailable.",
            )
        from packages.ingestion.embedder import EmbeddingClient
        embedder = EmbeddingClient(api_key=api_key)
        return embedder.embed_query(query)


# ── Score fusion ──────────────────────────────────────────────────────────────

def _reciprocal_rank_fusion(
    vector_results: list[tuple[Chunk, float]],
    keyword_results: list[tuple[Chunk, float]],
    top_k: int,
    k: int = _RRF_K,
) -> list[tuple[Chunk, float]]:
    """
    Merge vector and keyword result lists using Reciprocal Rank Fusion.

    RRF score for a chunk = Σ 1/(k + rank_i) across each result list.
    This is parameter-free, robust, and consistently outperforms score interpolation
    when the two result lists use different score scales (distances vs similarities).

    Returns list of (chunk, rrf_score) sorted descending by score, truncated to top_k.
    """
    # Build chunk lookup: chunk_id → Chunk object
    chunk_map: dict[uuid.UUID, Chunk] = {}
    for chunk, _ in vector_results:
        chunk_map[chunk.chunk_id] = chunk
    for chunk, _ in keyword_results:
        chunk_map[chunk.chunk_id] = chunk

    scores: dict[uuid.UUID, float] = defaultdict(float)

    # Vector leg: sorted by ascending distance (lower = better), rank starts at 1
    for rank, (chunk, _) in enumerate(vector_results, start=1):
        scores[chunk.chunk_id] += 1.0 / (k + rank)

    # Keyword leg: sorted by descending similarity (higher = better), rank starts at 1
    for rank, (chunk, _) in enumerate(keyword_results, start=1):
        scores[chunk.chunk_id] += 1.0 / (k + rank)

    sorted_ids = sorted(scores.keys(), key=lambda cid: scores[cid], reverse=True)[:top_k]
    return [(chunk_map[cid], scores[cid]) for cid in sorted_ids]


def _to_evidence_chunk(chunk: Chunk, rrf_score: float) -> EvidenceChunk:
    return EvidenceChunk(
        chunk_id=chunk.chunk_id,
        document_id=chunk.document_id,
        document_title=chunk.document_title,
        document_type=chunk.document_type,
        section=chunk.section_title,
        content=chunk.content,
        relevance_score=round(rrf_score, 4),
        rerank_score=round(rrf_score, 4),
        source_metadata={
            "page_number": chunk.page_number,
            "section_number": chunk.section_number,
            "sensitivity": chunk.sensitivity,
            "product_area": chunk.product_area,
        },
    )
