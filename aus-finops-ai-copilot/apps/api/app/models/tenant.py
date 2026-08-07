"""
Tenant model — top-level organisational boundary.

In a real bank deployment, each business unit or regulated entity
would be a separate tenant. Data never crosses tenant boundaries.
"""
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.case import Case
    from app.models.document import Document


class Tenant(Base, TimestampMixin):
    __tablename__ = "tenants"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    abn: Mapped[str | None] = mapped_column(String(11))       # Australian Business Number
    afsl_number: Mapped[str | None] = mapped_column(String(20))  # AFSL licence number
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    config: Mapped[str | None] = mapped_column(Text)          # JSON config blob

    # Relationships
    cases: Mapped[list["Case"]] = relationship("Case", back_populates="tenant")
    documents: Mapped[list["Document"]] = relationship("Document", back_populates="tenant")

    def __repr__(self) -> str:
        return f"<Tenant {self.name}>"
