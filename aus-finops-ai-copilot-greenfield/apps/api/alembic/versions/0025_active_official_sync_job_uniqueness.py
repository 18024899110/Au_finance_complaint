"""Keep cancelled-in-progress official sync jobs inside the active uniqueness gate.

Revision ID: 0025_sync_job_active_unique
Revises: 0024_official_sync_reliability
"""

import sqlalchemy as sa
from alembic import op

revision = "0025_sync_job_active_unique"
down_revision = "0024_official_sync_reliability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("uq_official_sync_active_source_config", table_name="official_source_sync_jobs")
    op.create_index(
        "uq_official_sync_active_source_config",
        "official_source_sync_jobs",
        ["source_id", "source_config_version"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'retry_pending', 'processing')"),
    )


def downgrade() -> None:
    raise RuntimeError("Forward-only migration: preserve official sync job identity")
