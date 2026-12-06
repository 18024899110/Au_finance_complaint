"""Persist immutable graph-node operation results for crash-safe replay.

Revision ID: 0006_run_operations
Revises: 0005_outbox_dispatch_leases
Create Date: 2026-08-16
"""

import sqlalchemy as sa
from alembic import op

revision = "0006_run_operations"
down_revision = "0005_outbox_dispatch_leases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("uq_agent_run_tenant_run", "agent_runs", ["tenant_id", "run_id"])
    op.create_table(
        "run_operations",
        sa.Column("operation_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.String(length=128), nullable=False),
        sa.Column("operation_key", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="completed"),
        sa.Column("result_type", sa.String(length=64), nullable=False),
        sa.Column("result_id", sa.Uuid(), nullable=False),
        sa.Column("result_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_run_operations_tenant_run",
        ),
        sa.UniqueConstraint("run_id", "node_id", "operation_key", name="uq_run_operation_identity"),
        sa.CheckConstraint("status = 'completed'", name="ck_run_operation_completed"),
    )
    op.create_index("ix_run_operations_tenant_run", "run_operations", ["tenant_id", "run_id"])
    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_run_operation_mutation() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'run_operations are immutable';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER run_operations_immutable
          BEFORE UPDATE OR DELETE ON run_operations
          FOR EACH ROW EXECUTE FUNCTION reject_run_operation_mutation();
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM run_operations)").scalar():
        raise RuntimeError("Refusing downgrade: durable Run operations exist")
    op.execute("DROP TRIGGER IF EXISTS run_operations_immutable ON run_operations")
    op.execute("DROP FUNCTION IF EXISTS reject_run_operation_mutation()")
    op.drop_index("ix_run_operations_tenant_run", table_name="run_operations")
    op.drop_table("run_operations")
    op.drop_constraint("uq_agent_run_tenant_run", "agent_runs", type_="unique")
