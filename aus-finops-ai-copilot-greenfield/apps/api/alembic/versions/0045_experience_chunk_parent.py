"""Add the deterministic Parent/Child relation for sanitized experience chunks."""

import sqlalchemy as sa
from alembic import op

revision = "0045_experience_chunk_parent"
down_revision = "0044_experience_stage_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("experience_chunks", sa.Column("parent_chunk_id", sa.Uuid(), nullable=True))
    op.add_column(
        "experience_chunks",
        sa.Column("chunk_config_version", sa.String(128), nullable=False, server_default="pending"),
    )
    op.create_index(
        "ix_experience_chunks_version_kind_ordinal",
        "experience_chunks",
        ["version_id", "chunk_kind", "ordinal"],
        unique=True,
    )


def downgrade() -> None:
    raise RuntimeError("Plan 07 experience history is forward-only; use a reviewed forward fix")
