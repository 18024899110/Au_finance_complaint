"""
User and role models.

Roles:
  operator        — creates and updates cases
  reviewer        — approves/rejects AI drafts
  admin           — full access + audit log
  compliance_lead — escalation target, read-all

Phase 9 will add JWT integration and password hashing.
"""
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import String, Boolean, ForeignKey, Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.tenant import Tenant


class UserRole(str):
    OPERATOR        = "operator"
    REVIEWER        = "reviewer"
    ADMIN           = "admin"
    COMPLIANCE_LEAD = "compliance_lead"


class User(Base, TimestampMixin):
    __tablename__ = "users"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.tenant_id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(
        SAEnum("operator", "reviewer", "admin", "compliance_lead", name="user_role_enum"),
        nullable=False,
        default="operator",
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Hashed password — populated in Phase 9
    hashed_password: Mapped[str | None] = mapped_column(String(255))

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="users")

    def __repr__(self) -> str:
        return f"<User {self.email} role={self.role}>"
