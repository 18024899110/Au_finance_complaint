"""Add durable attachment upload admission reservations.

Revision ID: 0009_upload_reservations
Revises: 0008_attachment_evidence
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0009_upload_reservations"
down_revision = "0008_attachment_evidence"
branch_labels = None
depends_on = None

NOW = sa.text("CURRENT_TIMESTAMP")


def upgrade() -> None:
    op.create_table(
        "attachment_upload_reservations",
        sa.Column("upload_reservation_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("client_request_id", sa.String(128), nullable=False),
        sa.Column("attachment_id", UUID, nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("processing_job_id", UUID, nullable=True),
        sa.Column("reserved_bytes", sa.BigInteger(), nullable=False),
        sa.Column("actual_bytes", sa.BigInteger(), nullable=True),
        sa.Column("storage_key", sa.String(512), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="reserved"),
        sa.Column("failure_code", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("reserved_bytes > 0", name="ck_upload_reservation_bytes_positive"),
        sa.CheckConstraint(
            "actual_bytes IS NULL OR actual_bytes > 0", name="ck_upload_reservation_actual_bytes_positive"
        ),
        sa.CheckConstraint(
            "status IN ('reserved', 'stored', 'completed', 'failed', 'orphaned')",
            name="ck_upload_reservation_status",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.case_id"],
            name="fk_upload_reservations_tenant_case",
        ),
        sa.UniqueConstraint(
            "tenant_id", "case_id", "client_request_id", name="uq_upload_reservation_client_request"
        ),
    )
    op.create_index(
        "ix_upload_reservations_tenant_case_status",
        "attachment_upload_reservations",
        ["tenant_id", "case_id", "status"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM attachment_upload_reservations)").scalar():
        raise RuntimeError("Refusing downgrade: attachment upload reservations exist")
    op.drop_table("attachment_upload_reservations")
