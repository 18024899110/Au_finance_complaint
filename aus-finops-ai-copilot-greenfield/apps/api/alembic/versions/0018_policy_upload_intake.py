"""Add independent safe-intake records for tenant policy uploads.

Revision ID: 0018_policy_upload_intake
Revises: 0017_collection_state_fk
"""

import sqlalchemy as sa
from alembic import op

revision = "0018_policy_upload_intake"
down_revision = "0017_collection_state_fk"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_policy_upload_reservations",
        sa.Column("upload_reservation_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("client_request_id", sa.String(128), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("source_version_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("product_area", sa.String(128), nullable=False),
        sa.Column("jurisdiction", sa.String(64), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date()),
        sa.Column("submitted_mime_type", sa.String(128), nullable=False),
        sa.Column("reserved_bytes", sa.BigInteger(), nullable=False),
        sa.Column("actual_bytes", sa.BigInteger()),
        sa.Column("storage_key", sa.String(512)),
        sa.Column("processing_job_id", sa.Uuid()),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("failure_code", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.UniqueConstraint("tenant_id", "client_request_id", name="uq_policy_upload_client_request"),
        sa.CheckConstraint("reserved_bytes > 0", name="ck_policy_upload_reserved_bytes"),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_policy_upload_effective_dates",
        ),
    )
    op.create_table(
        "tenant_policy_processing_jobs",
        sa.Column("processing_job_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("policy_id", sa.Uuid(), sa.ForeignKey("tenant_policies.policy_id"), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("source_version_id", sa.Uuid(), nullable=False),
        sa.Column("current_stage", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("lease_owner", sa.String(128)),
        sa.Column("lease_token", sa.Uuid()),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("error_code", sa.String(64)),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint("version > 0", name="ck_policy_processing_job_version"),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'retry_pending', 'completed', 'failed', 'cancelled')",
            name="ck_policy_processing_job_status",
        ),
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table_name in ("tenant_policy_processing_jobs", "tenant_policy_upload_reservations"):
        if bind.exec_driver_sql(f"SELECT EXISTS (SELECT 1 FROM {table_name})").scalar():
            raise RuntimeError(f"Refusing downgrade: {table_name} contains records")
    op.drop_table("tenant_policy_processing_jobs")
    op.drop_table("tenant_policy_upload_reservations")
