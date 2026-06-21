"""
RetrievalLog model — every search query logged for audit and evaluation.

Logs are used to:
- audit what was retrieved for each case analysis
- evaluate retrieval quality offline (Phase 10)
- detect retrieval regressions after document updates
"""
import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RetrievalLog(Base):
    __tablename__ = "retrieval_logs"
    __table_args__ = (
        Index("ix_retrieval_logs_case", "case_id"),
        Index("ix_retrieval_logs_tenant_created", "tenant_id", "created_at"),
    )

    log_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.case_id", ondelete="SET NULL")
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    # Query details
    query: Mapped[str] = mapped_column(Text, nullable=False)
    document_types_filter: Mapped[list | None] = mapped_column(ARRAY(String))
    product_area_filter: Mapped[str | None] = mapped_column(String(100))
    top_k_requested: Mapped[int] = mapped_column(Integer, nullable=False, default=10)

    # Results
    returned_chunk_ids: Mapped[list | None] = mapped_column(ARRAY(UUID(as_uuid=True)))
    vector_scores: Mapped[dict | None] = mapped_column(JSONB)    # chunk_id -> score
    rerank_scores: Mapped[dict | None] = mapped_column(JSONB)    # chunk_id -> rerank_score
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default="now()")

    def __repr__(self) -> str:
        return f"<RetrievalLog {self.log_id} query='{self.query[:30]}'>"
