"""Add durable official-source sync uniqueness and receipt attempt identity.

Revision ID: 0024_official_sync_reliability
Revises: 0023_official_snapshot_lifecycle
"""

import sqlalchemy as sa
from alembic import op

revision = "0024_official_sync_reliability"
down_revision = "0023_official_snapshot_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "official_sync_receipts",
        sa.Column(
            "sync_job_id",
            sa.Uuid(),
            sa.ForeignKey("official_source_sync_jobs.sync_job_id"),
        ),
    )
    op.add_column("official_sync_receipts", sa.Column("attempt_number", sa.Integer()))
    op.alter_column(
        "official_sync_receipts",
        "content_hash",
        existing_type=sa.String(length=64),
        nullable=True,
    )
    op.alter_column(
        "official_sync_receipts",
        "final_canonical_url",
        existing_type=sa.String(length=2048),
        nullable=True,
    )
    op.alter_column(
        "official_sync_receipts",
        "safety_manifest_ref",
        existing_type=sa.String(length=512),
        nullable=True,
    )
    op.drop_constraint("uq_sync_receipt_hash", "official_sync_receipts", type_="unique")
    op.create_unique_constraint(
        "uq_official_sync_receipt_attempt",
        "official_sync_receipts",
        ["sync_job_id", "attempt_number"],
    )
    op.create_check_constraint(
        "ck_official_sync_receipt_content_hash",
        "official_sync_receipts",
        "(result_kind = 'not_modified' AND content_hash IS NULL) OR "
        "(result_kind <> 'not_modified' AND content_hash IS NOT NULL)",
    )
    op.drop_constraint("uq_official_sync_attempt_number", "official_source_sync_attempts", type_="unique")
    op.create_unique_constraint(
        "uq_official_sync_attempt_outcome",
        "official_source_sync_attempts",
        ["sync_job_id", "attempt_number", "outcome"],
    )
    op.create_index(
        "uq_official_sync_active_source_config",
        "official_source_sync_jobs",
        ["source_id", "source_config_version"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'retry_pending', 'processing') AND NOT cancel_requested"),
    )
    if op.get_bind().dialect.name == "postgresql":
        for table_name in ("official_source_sync_attempts", "official_sync_receipts"):
            op.execute(f"DROP TRIGGER IF EXISTS {table_name}_append_only ON {table_name}")
            op.execute(
                f"CREATE TRIGGER {table_name}_append_only "
                f"BEFORE UPDATE OR DELETE ON {table_name} "
                "FOR EACH ROW EXECUTE FUNCTION reject_policy_retrieval_mutation()"
            )


def downgrade() -> None:
    raise RuntimeError("Forward-only migration: preserve official sync attempt evidence")
