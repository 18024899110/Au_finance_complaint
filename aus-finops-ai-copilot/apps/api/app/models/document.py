"""
Document, DocumentVersion, and CaseAttachment models.

Document      — knowledge base entry (policy, product terms, historical case, template)
DocumentVersion — versioned storage reference for each upload
CaseAttachment  — customer-submitted evidence files attached to a specific complaint case
"""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, TenantMixin

if TYPE_CHECKING:
    from app.models.tenant import Tenant
    from app.models.chunk import Chunk


class Document(Base, TimestampMixin, TenantMixin):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_tenant_type", "tenant_id", "document_type"),
        Index("ix_documents_tenant_product", "tenant_id", "product_area"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.tenant_id"), nullable=False, index=True
    )

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    document_type: Mapped[str] = mapped_column(
        String(50), nullable=False, index=True
        # policy | product_terms | historical_case | template | manual
    )
    product_area: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    sensitivity: Mapped[str] = mapped_column(
        String(20), nullable=False, default="internal"
        # internal | confidential | restricted
    )

    # Ingestion pipeline status
    ingestion_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
        # pending | processing | indexed | failed
    )
    ingestion_error: Mapped[str | None] = mapped_column(Text)

    # Current active version
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict, nullable=False)

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="documents")
    versions: Mapped[list["DocumentVersion"]] = relationship(
        "DocumentVersion", back_populates="document", order_by="DocumentVersion.created_at"
    )
    chunks: Mapped[list["Chunk"]] = relationship("Chunk", back_populates="document")

    def __repr__(self) -> str:
        return f"<Document {self.title[:40]} type={self.document_type}>"


class DocumentVersion(Base, TimestampMixin):
    __tablename__ = "document_versions"

    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.document_id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    storage_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(500), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)  # SHA-256
    effective_date: Mapped[datetime | None] = mapped_column()
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")

    # Relationships
    document: Mapped["Document"] = relationship("Document", back_populates="versions")
    chunks: Mapped[list["Chunk"]] = relationship("Chunk", back_populates="version")

    def __repr__(self) -> str:
        return f"<DocumentVersion doc={self.document_id} v={self.version_number}>"


class CaseAttachment(Base, TimestampMixin):
    """Evidence files uploaded by the operator and linked to a specific case."""
    __tablename__ = "case_attachments"

    attachment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.case_id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[str | None] = mapped_column(String(1000))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    def __repr__(self) -> str:
        return f"<CaseAttachment {self.filename} case={self.case_id}>"
