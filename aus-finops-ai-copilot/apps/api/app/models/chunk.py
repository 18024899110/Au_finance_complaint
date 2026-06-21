"""
Chunk model — document fragments stored with embeddings for vector search.

Each chunk represents a section of a knowledge base document.
The embedding column uses pgvector for ANN similarity search.
Metadata retained per-chunk for permission-aware filtering and citation attribution.
"""
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

# pgvector SQLAlchemy type
try:
    from pgvector.sqlalchemy import Vector
    VECTOR_TYPE = Vector(1536)  # text-embedding-3-small dimensions
except ImportError:
    # Fallback for environments without pgvector installed yet
    from sqlalchemy import Text as Vector  # type: ignore[assignment]
    VECTOR_TYPE = Text()  # type: ignore[assignment]

if TYPE_CHECKING:
    from app.models.document import Document, DocumentVersion


class Chunk(Base, TimestampMixin):
    """
    A semantically meaningful fragment of a knowledge base document.

    Indexed for:
    - Vector similarity (pgvector HNSW index on embedding)
    - Full-text keyword search (pg_trgm GIN index on content)
    - Metadata filtering (document_type, product_area, sensitivity, tenant_id)
    """
    __tablename__ = "chunks"
    __table_args__ = (
        # Composite index for tenant-scoped retrieval with metadata filtering
        Index("ix_chunks_tenant_type_product", "tenant_id", "document_type", "product_area"),
        # Sensitivity-aware access control
        Index("ix_chunks_sensitivity", "sensitivity"),
        # Active chunks only (superseded = False)
        Index("ix_chunks_active", "superseded"),
    )

    chunk_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.document_id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_versions.version_id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)

    # ── Content ───────────────────────────────────────────────────────────────
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # ── Embedding vector (pgvector) ───────────────────────────────────────────
    # HNSW index created in Alembic migration (cannot be expressed as column arg)
    embedding: Mapped[list[float] | None] = mapped_column(VECTOR_TYPE)

    # ── Source metadata (retained for citation attribution) ───────────────────
    document_title: Mapped[str] = mapped_column(String(500), nullable=False)
    document_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    product_area: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    section_title: Mapped[str | None] = mapped_column(String(500))
    section_number: Mapped[str | None] = mapped_column(String(50))
    page_number: Mapped[int | None] = mapped_column(Integer)

    # ── Security classification ───────────────────────────────────────────────
    sensitivity: Mapped[str] = mapped_column(
        String(20), nullable=False, default="internal", index=True
    )
    permission_scope: Mapped[str] = mapped_column(
        String(50), nullable=False, default="all_roles"
    )

    # ── Version lifecycle ─────────────────────────────────────────────────────
    superseded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # ── Additional structured metadata ────────────────────────────────────────
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict, nullable=False)

    # Relationships
    document: Mapped["Document"] = relationship("Document", back_populates="chunks")
    version: Mapped["DocumentVersion"] = relationship("DocumentVersion", back_populates="chunks")

    def __repr__(self) -> str:
        return f"<Chunk {self.chunk_id} doc={self.document_id} tokens={self.token_count}>"
