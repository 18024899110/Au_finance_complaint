"""Add append-only lifecycle evidence for immutable official snapshots.

Revision ID: 0023_official_snapshot_lifecycle
Revises: 0022_platform_scope
"""

from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "0023_official_snapshot_lifecycle"
down_revision = "0022_platform_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "official_snapshot_lifecycle_states",
        sa.Column("snapshot_id", sa.Uuid(), sa.ForeignKey("official_snapshots.snapshot_id"), primary_key=True),
        sa.Column("source_id", sa.Uuid(), sa.ForeignKey("official_source_allowlists.source_id"), nullable=False),
        sa.Column("source_version_id", sa.Uuid(), nullable=False),
        sa.Column("approval_status", sa.String(32), nullable=False),
        sa.Column("activation_status", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint("version > 0", name="ck_official_snapshot_lifecycle_state_version"),
    )
    op.create_table(
        "official_snapshot_lifecycle_events",
        sa.Column("event_id", sa.Uuid(), primary_key=True),
        sa.Column("snapshot_id", sa.Uuid(), sa.ForeignKey("official_snapshots.snapshot_id"), nullable=False),
        sa.Column("event_number", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("approval_status", sa.String(32), nullable=False),
        sa.Column("activation_status", sa.String(32), nullable=False),
        sa.Column("actor_id", sa.Uuid()),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint("event_number > 0", name="ck_official_snapshot_lifecycle_event_number"),
        sa.UniqueConstraint("snapshot_id", "event_number", name="uq_official_snapshot_lifecycle_event_number"),
    )
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT snapshot_id, source_id, source_version_id, approval_status, activation_status "
            "FROM official_snapshots"
        )
    ).mappings()
    for row in rows:
        op.bulk_insert(
            sa.table(
                "official_snapshot_lifecycle_states",
                sa.column("snapshot_id", sa.Uuid()),
                sa.column("source_id", sa.Uuid()),
                sa.column("source_version_id", sa.Uuid()),
                sa.column("approval_status", sa.String()),
                sa.column("activation_status", sa.String()),
                sa.column("version", sa.Integer()),
            ),
            [{**row, "version": 1}],
        )
        op.bulk_insert(
            sa.table(
                "official_snapshot_lifecycle_events",
                sa.column("event_id", sa.Uuid()),
                sa.column("snapshot_id", sa.Uuid()),
                sa.column("event_number", sa.Integer()),
                sa.column("event_type", sa.String()),
                sa.column("approval_status", sa.String()),
                sa.column("activation_status", sa.String()),
                sa.column("actor_id", sa.Uuid()),
                sa.column("reason_code", sa.String()),
            ),
            [
                {
                    "event_id": uuid4(),
                    "snapshot_id": row["snapshot_id"],
                    "event_number": 1,
                    "event_type": "migrated_initial_state",
                    "approval_status": row["approval_status"],
                    "activation_status": row["activation_status"],
                    "actor_id": None,
                    "reason_code": "official_snapshot_lifecycle_projection_migration",
                }
            ],
        )
    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE TRIGGER official_snapshot_lifecycle_events_append_only "
            "BEFORE UPDATE OR DELETE ON official_snapshot_lifecycle_events "
            "FOR EACH ROW EXECUTE FUNCTION reject_policy_retrieval_mutation()"
        )


def downgrade() -> None:
    raise RuntimeError("Forward-only migration: preserve official snapshot lifecycle evidence")
