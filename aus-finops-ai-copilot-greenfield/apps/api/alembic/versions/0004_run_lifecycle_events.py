"""Add durable Run lifecycle scope and business-event cursor records.

Revision ID: 0004_run_lifecycle_events
Revises: 0003_encrypt_messages
Create Date: 2026-08-16
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_run_lifecycle_events"
down_revision = "0003_encrypt_messages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("case_id", sa.Uuid(), nullable=True))
    op.add_column("agent_runs", sa.Column("conversation_id", sa.Uuid(), nullable=True))
    op.add_column(
        "agent_runs", sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("agent_runs", sa.Column("recovery_owner", sa.String(length=128), nullable=True))
    op.add_column(
        "agent_runs",
        sa.Column("recovery_lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        """
        UPDATE agent_runs AS run
        SET case_id = conversation.case_id,
            conversation_id = conversation.conversation_id
        FROM conversation_turns AS turn
        JOIN conversations AS conversation ON conversation.conversation_id = turn.conversation_id
        WHERE turn.turn_id = run.turn_id
        """
    )
    op.alter_column("agent_runs", "case_id", nullable=False)
    op.alter_column("agent_runs", "conversation_id", nullable=False)
    op.create_foreign_key("fk_agent_runs_case", "agent_runs", "cases", ["case_id"], ["case_id"])
    op.create_foreign_key(
        "fk_agent_runs_conversation",
        "agent_runs",
        "conversations",
        ["conversation_id"],
        ["conversation_id"],
    )
    op.create_index("ix_agent_runs_tenant_case_status", "agent_runs", ["tenant_id", "case_id", "status"])

    op.create_table(
        "run_events",
        sa.Column("event_id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("event_uuid", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("case_id", sa.Uuid(), sa.ForeignKey("cases.case_id"), nullable=False),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("conversations.conversation_id"),
            nullable=False,
        ),
        sa.Column(
            "turn_id", sa.Uuid(), sa.ForeignKey("conversation_turns.turn_id"), nullable=False
        ),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_runs.run_id"), nullable=False),
        sa.Column("event_key", sa.String(length=255), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("schema_version", sa.String(length=16), nullable=False, server_default="1"),
        sa.Column("visibility", sa.String(length=32), nullable=False, server_default="case_workspace"),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("event_uuid", name="uq_run_event_uuid"),
        sa.UniqueConstraint("event_key", name="uq_run_event_key"),
    )
    op.create_index("ix_run_events_tenant_run_cursor", "run_events", ["tenant_id", "run_id", "event_id"])
    op.create_index("ix_run_events_run_cursor", "run_events", ["run_id", "event_id"])
    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_run_event_mutation() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'run_events are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER run_events_immutable
          BEFORE UPDATE OR DELETE ON run_events
          FOR EACH ROW EXECUTE FUNCTION reject_run_event_mutation();
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM run_events)").scalar():
        raise RuntimeError("Refusing downgrade: durable Run events exist")
    op.execute("DROP TRIGGER IF EXISTS run_events_immutable ON run_events")
    op.execute("DROP FUNCTION IF EXISTS reject_run_event_mutation()")
    op.drop_table("run_events")
    op.drop_index("ix_agent_runs_tenant_case_status", table_name="agent_runs")
    op.drop_constraint("fk_agent_runs_conversation", "agent_runs", type_="foreignkey")
    op.drop_constraint("fk_agent_runs_case", "agent_runs", type_="foreignkey")
    op.drop_column("agent_runs", "recovery_lease_expires_at")
    op.drop_column("agent_runs", "recovery_owner")
    op.drop_column("agent_runs", "cancel_requested_at")
    op.drop_column("agent_runs", "conversation_id")
    op.drop_column("agent_runs", "case_id")
