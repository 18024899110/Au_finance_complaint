"""Persist immutable historical-experience adoption receipts.

Revision ID: 0046_experience_usage_adoptions
Revises: 0045_experience_chunk_parent
"""

import sqlalchemy as sa
from alembic import op

revision = "0046_experience_usage_adoptions"
down_revision = "0045_experience_chunk_parent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "experience_usage_adoptions",
        sa.Column("adoption_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("usage_id", sa.Uuid(), nullable=False),
        sa.Column("usage_item_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("draft_version_id", sa.Uuid(), nullable=True),
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["usage_id"], ["experience_usage.usage_id"]),
        sa.ForeignKeyConstraint(["usage_item_id"], ["experience_usage_items.usage_item_id"]),
        sa.ForeignKeyConstraint(["version_id"], ["experience_versions.version_id"]),
        sa.PrimaryKeyConstraint("adoption_id"),
    )
    op.create_index(
        "uq_experience_usage_adoptions_operation_version",
        "experience_usage_adoptions",
        ["tenant_id", "operation_id", "version_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_experience_usage_adoptions_operation_version", table_name="experience_usage_adoptions"
    )
    op.drop_table("experience_usage_adoptions")
