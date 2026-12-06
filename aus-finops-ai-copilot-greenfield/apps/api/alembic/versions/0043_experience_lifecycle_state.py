"""Add CAS-protected current state for immutable experience versions."""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0043_experience_lifecycle"
down_revision = "0042_experience_source_case"
branch_labels = None
depends_on = None

UUID = sa.Uuid()
NOW = sa.text("CURRENT_TIMESTAMP")


def _id(name: str) -> sa.Column[Any]:
    return sa.Column(name, UUID, primary_key=True, nullable=False)


def upgrade() -> None:
    op.create_table(
        "experience_version_lifecycle_states",
        _id("version_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("experience_id", UUID, nullable=False),
        sa.Column("lifecycle_status", sa.String(40), nullable=False),
        sa.Column("privacy_approval_id", UUID),
        sa.Column("knowledge_approval_id", UUID),
        sa.Column("privacy_assessment_id", UUID),
        sa.Column("state_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.ForeignKeyConstraint(["version_id"], ["experience_versions.version_id"]),
        sa.UniqueConstraint("tenant_id", "version_id", name="uq_experience_lifecycle_tenant_version"),
    )
    op.create_index(
        "ix_experience_lifecycle_tenant_status",
        "experience_version_lifecycle_states",
        ["tenant_id", "lifecycle_status"],
    )


def downgrade() -> None:
    raise RuntimeError("Plan 07 experience history is forward-only; use a reviewed forward fix")
