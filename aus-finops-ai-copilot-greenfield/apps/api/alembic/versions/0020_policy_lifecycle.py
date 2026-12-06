"""Add append-only policy lifecycle events and CAS state projections.

Revision ID: 0020_policy_lifecycle
Revises: 0019_source_noncase
"""

from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "0020_policy_lifecycle"
down_revision = "0019_source_noncase"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "policy_version_lifecycle_states",
        sa.Column("policy_version_id", sa.Uuid(), sa.ForeignKey("tenant_policy_versions.policy_version_id"), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("policy_id", sa.Uuid(), sa.ForeignKey("tenant_policies.policy_id"), nullable=False),
        sa.Column("source_version_id", sa.Uuid(), nullable=False),
        sa.Column("approval_status", sa.String(32), nullable=False),
        sa.Column("activation_status", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint("version > 0", name="ck_policy_lifecycle_state_version"),
    )
    op.create_table(
        "policy_version_lifecycle_events",
        sa.Column("event_id", sa.Uuid(), primary_key=True),
        sa.Column("policy_version_id", sa.Uuid(), sa.ForeignKey("tenant_policy_versions.policy_version_id"), nullable=False),
        sa.Column("event_number", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("approval_status", sa.String(32), nullable=False),
        sa.Column("activation_status", sa.String(32), nullable=False),
        sa.Column("actor_id", sa.Uuid()),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint("event_number > 0", name="ck_policy_lifecycle_event_number"),
        sa.UniqueConstraint("policy_version_id", "event_number", name="uq_policy_lifecycle_event_number"),
    )
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT policy_version_id, tenant_id, policy_id, source_version_id, approval_status, activation_status "
            "FROM tenant_policy_versions"
        )
    ).mappings()
    for row in rows:
        op.bulk_insert(
            sa.table(
                "policy_version_lifecycle_states",
                sa.column("policy_version_id", sa.Uuid()),
                sa.column("tenant_id", sa.Uuid()),
                sa.column("policy_id", sa.Uuid()),
                sa.column("source_version_id", sa.Uuid()),
                sa.column("approval_status", sa.String()),
                sa.column("activation_status", sa.String()),
                sa.column("version", sa.Integer()),
            ),
            [{**row, "version": 1}],
        )
        op.bulk_insert(
            sa.table(
                "policy_version_lifecycle_events",
                sa.column("event_id", sa.Uuid()),
                sa.column("policy_version_id", sa.Uuid()),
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
                    "policy_version_id": row["policy_version_id"],
                    "event_number": 1,
                    "event_type": "migrated_initial_state",
                    "approval_status": row["approval_status"],
                    "activation_status": row["activation_status"],
                    "actor_id": None,
                    "reason_code": "policy_lifecycle_projection_migration",
                }
            ],
        )
    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE TRIGGER policy_version_lifecycle_events_append_only "
            "BEFORE UPDATE OR DELETE ON policy_version_lifecycle_events "
            "FOR EACH ROW EXECUTE FUNCTION reject_policy_retrieval_mutation()"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM policy_version_lifecycle_events WHERE event_number > 1)").scalar():
        raise RuntimeError("Refusing downgrade: policy lifecycle transitions exist")
    if bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS policy_version_lifecycle_events_append_only ON policy_version_lifecycle_events")
    op.drop_table("policy_version_lifecycle_events")
    op.drop_table("policy_version_lifecycle_states")
