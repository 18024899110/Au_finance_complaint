"""Add durable dispatcher lease state to transactional Outbox events.

Revision ID: 0005_outbox_dispatch_leases
Revises: 0004_run_lifecycle_events
Create Date: 2026-08-16
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_outbox_dispatch_leases"
down_revision = "0004_run_lifecycle_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("outbox_events", sa.Column("lease_owner", sa.String(length=128), nullable=True))
    op.add_column(
        "outbox_events", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "outbox_events",
        sa.Column("dispatch_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_check_constraint(
        "ck_outbox_lease_pair",
        "outbox_events",
        "(lease_owner IS NULL) = (lease_expires_at IS NULL)",
    )
    op.create_check_constraint(
        "ck_outbox_dispatch_attempts_nonnegative",
        "outbox_events",
        "dispatch_attempts >= 0",
    )
    op.create_index(
        "ix_outbox_lease_eligibility",
        "outbox_events",
        ["status", "available_at", "lease_expires_at", "tenant_id", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM outbox_events)").scalar():
        raise RuntimeError("Refusing downgrade: transactional Outbox history exists")
    op.drop_index("ix_outbox_lease_eligibility", table_name="outbox_events")
    op.drop_constraint("ck_outbox_dispatch_attempts_nonnegative", "outbox_events")
    op.drop_constraint("ck_outbox_lease_pair", "outbox_events")
    op.drop_column("outbox_events", "dispatch_attempts")
    op.drop_column("outbox_events", "lease_expires_at")
    op.drop_column("outbox_events", "lease_owner")
