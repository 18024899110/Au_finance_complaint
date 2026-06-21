"""
Citation model — evidence-to-claim mappings in AI-generated drafts.

Every significant claim in the draft response must have a corresponding
Citation record linking it to a specific chunk in the knowledge base.

The citation verification step (deterministic backend logic) sets verified=True
only when the chunk content actually supports the claim. Unsupported claims
are flagged and escalate the case to human review.
"""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Citation(Base):
    __tablename__ = "citations"
    __table_args__ = (
        Index("ix_citations_case_draft", "case_id", "draft_id"),
        Index("ix_citations_chunk", "chunk_id"),
    )

    citation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.case_id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflow_runs.run_id", ondelete="CASCADE"),
        nullable=False
    )
    # draft_id tracks which version of the draft this citation belongs to
    # (a case may have multiple drafts across redraft cycles)
    draft_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)

    # The chunk that provides the evidence
    chunk_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chunks.chunk_id", ondelete="SET NULL"),
        nullable=True  # SET NULL if chunk is deleted
    )

    # The specific text claim in the draft being supported
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)

    # Source attribution (denormalised for display without joins)
    source_document_title: Mapped[str] = mapped_column(String(500), nullable=False)
    source_section: Mapped[str | None] = mapped_column(String(500))
    source_document_type: Mapped[str] = mapped_column(String(50), nullable=False)

    # Verification outcome
    support_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="direct"
        # direct | inferred | partial | unsupported
    )
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verification_note: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default="now()")

    def __repr__(self) -> str:
        return f"<Citation {self.citation_id} support={self.support_type} verified={self.verified}>"
