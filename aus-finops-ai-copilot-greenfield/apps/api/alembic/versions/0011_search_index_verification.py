"""Persist Strong Milvus readback proofs for index jobs.

Revision ID: 0011_search_index_verification
Revises: 0010_processing_job_status
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0011_search_index_verification"
down_revision = "0010_processing_job_status"
branch_labels = None
depends_on = None
NOW = sa.text("CURRENT_TIMESTAMP")


def upgrade() -> None:
    op.create_table(
        "search_index_verifications",
        sa.Column("verification_id", UUID, primary_key=True),
        sa.Column("job_id", UUID, sa.ForeignKey("search_index_jobs.job_id"), nullable=False),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("physical_collection", sa.String(256), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=False),
        sa.Column("expected_content_hash", sa.String(64), nullable=False),
        sa.Column("observed_identity_hash", sa.String(64), nullable=False),
        sa.Column("observed_projection_hash", sa.String(64), nullable=False),
        sa.Column("consistency_level", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("observed_metadata", sa.JSON(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("consistency_level = 'strong'", name="ck_index_verification_strong"),
        sa.CheckConstraint("status IN ('verified', 'mismatch')", name="ck_index_verification_status"),
        sa.UniqueConstraint("job_id", name="uq_index_verification_job"),
    )


def downgrade() -> None:
    op.drop_table("search_index_verifications")
