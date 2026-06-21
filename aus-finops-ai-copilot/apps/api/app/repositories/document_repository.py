"""
Document and chunk repositories.
"""
import uuid

from sqlalchemy import select, and_, desc, update as sa_update

from app.models.document import Document, DocumentVersion, CaseAttachment
from app.models.chunk import Chunk
from app.repositories.base import BaseRepository


class DocumentRepository(BaseRepository[Document]):
    model = Document

    async def get_by_id_and_tenant(
        self, document_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Document | None:
        stmt = select(Document).where(
            Document.document_id == document_id,
            Document.tenant_id == tenant_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_tenant(
        self,
        tenant_id: uuid.UUID,
        document_type: str | None = None,
        product_area: str | None = None,
        ingestion_status: str | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> tuple[list[Document], int]:
        filters = [Document.tenant_id == tenant_id]
        if document_type:
            filters.append(Document.document_type == document_type)
        if product_area:
            filters.append(Document.product_area == product_area)
        if ingestion_status:
            filters.append(Document.ingestion_status == ingestion_status)

        stmt = (
            select(Document)
            .where(and_(*filters))
            .order_by(desc(Document.created_at))
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        docs = list(result.scalars().all())
        total = await self.count(*filters)
        return docs, total

    async def set_ingestion_status(
        self,
        document_id: uuid.UUID,
        status: str,
        error: str | None = None,
        chunk_count: int | None = None,
    ) -> None:
        """Called by the worker after ingestion pipeline completes."""
        stmt = (
            sa_update(Document)
            .where(Document.document_id == document_id)
            .values(
                ingestion_status=status,
                ingestion_error=error,
            )
        )
        await self.session.execute(stmt)

    async def list_versions(self, document_id: uuid.UUID) -> list[DocumentVersion]:
        stmt = (
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(desc(DocumentVersion.version_number))
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class ChunkRepository(BaseRepository[Chunk]):
    model = Chunk

    async def supersede_document_chunks(self, document_id: uuid.UUID) -> None:
        """Mark all chunks of a document as superseded when a new version is ingested."""
        stmt = (
            sa_update(Chunk)
            .where(Chunk.document_id == document_id, Chunk.superseded.is_(False))
            .values(superseded=True)
        )
        await self.session.execute(stmt)

    async def count_active_for_document(self, document_id: uuid.UUID) -> int:
        return await self.count(
            Chunk.document_id == document_id,
            Chunk.superseded.is_(False),
        )

    async def vector_search(
        self,
        embedding: list[float],
        tenant_id: uuid.UUID,
        document_types: list[str] | None = None,
        product_area: str | None = None,
        top_k: int = 10,
        sensitivity_levels: list[str] | None = None,
    ) -> list[tuple[Chunk, float]]:
        """
        ANN cosine similarity search using pgvector HNSW index.

        Returns list of (chunk, cosine_distance) tuples.
        Lower distance = more similar. Distance range: [0.0, 2.0].
        Convert to similarity: score = 1.0 - distance.
        """
        from pgvector.sqlalchemy import cosine_distance

        filters = [
            Chunk.tenant_id == tenant_id,
            Chunk.superseded.is_(False),
            Chunk.embedding.is_not(None),
        ]
        if document_types:
            filters.append(Chunk.document_type.in_(document_types))
        if product_area:
            filters.append(Chunk.product_area == product_area)
        if sensitivity_levels:
            filters.append(Chunk.sensitivity.in_(sensitivity_levels))

        distance_expr = cosine_distance(Chunk.embedding, embedding).label("distance")
        stmt = (
            select(Chunk, distance_expr)
            .where(and_(*filters))
            .order_by(distance_expr)
            .limit(top_k)
        )
        result = await self.session.execute(stmt)
        return [(row.Chunk, float(row.distance)) for row in result]

    async def keyword_search(
        self,
        query: str,
        tenant_id: uuid.UUID,
        document_types: list[str] | None = None,
        product_area: str | None = None,
        top_k: int = 10,
        sensitivity_levels: list[str] | None = None,
    ) -> list[tuple[Chunk, float]]:
        """
        Trigram-based keyword search using pg_trgm similarity.

        Used as the keyword leg of hybrid retrieval.
        Returns list of (chunk, similarity_score) tuples.
        Higher similarity = more relevant. Range: [0.0, 1.0].
        """
        from sqlalchemy import func

        filters = [
            Chunk.tenant_id == tenant_id,
            Chunk.superseded.is_(False),
            # Minimum similarity threshold — avoids returning completely unrelated chunks
            func.similarity(Chunk.content, query) > 0.1,
        ]
        if document_types:
            filters.append(Chunk.document_type.in_(document_types))
        if product_area:
            filters.append(Chunk.product_area == product_area)
        if sensitivity_levels:
            filters.append(Chunk.sensitivity.in_(sensitivity_levels))

        similarity_expr = func.similarity(Chunk.content, query).label("sim_score")
        stmt = (
            select(Chunk, similarity_expr)
            .where(and_(*filters))
            .order_by(similarity_expr.desc())
            .limit(top_k)
        )
        result = await self.session.execute(stmt)
        return [(row.Chunk, float(row.sim_score)) for row in result]


class CaseAttachmentRepository(BaseRepository[CaseAttachment]):
    model = CaseAttachment

    async def list_for_case(self, case_id: uuid.UUID) -> list[CaseAttachment]:
        stmt = (
            select(CaseAttachment)
            .where(CaseAttachment.case_id == case_id)
            .order_by(CaseAttachment.created_at)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
