"""Create Greenfield Plan 02 conversation and transactional runtime structures.

Revision ID: 0002_conversation_runtime
Revises: 0001_platform_security
Create Date: 2026-08-16
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_conversation_runtime"
down_revision = "0001_platform_security"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cases",
        sa.Column("case_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("technical_state", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_cases_tenant", "cases", ["tenant_id"])
    op.create_table(
        "conversations",
        sa.Column("conversation_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("case_id", sa.Uuid(), sa.ForeignKey("cases.case_id"), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("active_turn_id", sa.Uuid(), nullable=True),
        sa.Column("summary_cursor", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("case_id", name="uq_conversation_case"),
        sa.CheckConstraint("is_primary", name="ck_conversation_is_primary"),
    )
    op.create_index("ix_conversations_tenant_case", "conversations", ["tenant_id", "case_id"])
    op.create_table(
        "conversation_messages",
        sa.Column("message_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "conversation_id", sa.Uuid(), sa.ForeignKey("conversations.conversation_id"), nullable=False
        ),
        sa.Column("turn_id", sa.Uuid(), nullable=True),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("message_type", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("conversation_id", "sequence_no", name="uq_message_sequence"),
    )
    op.create_index(
        "ix_messages_conversation_sequence", "conversation_messages", ["conversation_id", "sequence_no"]
    )
    op.create_table(
        "conversation_turns",
        sa.Column("turn_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "conversation_id", sa.Uuid(), sa.ForeignKey("conversations.conversation_id"), nullable=False
        ),
        sa.Column(
            "user_message_id", sa.Uuid(), sa.ForeignKey("conversation_messages.message_id"), nullable=False
        ),
        sa.Column("turn_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="accepted"),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("terminal_run_id", sa.Uuid(), nullable=True),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("conversation_id", "idempotency_key", name="uq_turn_idempotency"),
    )
    op.create_index(
        "uq_active_turn_per_conversation",
        "conversation_turns",
        ["conversation_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('accepted', 'running', 'cancelling')"),
    )
    op.create_index("ix_turns_conversation_created", "conversation_turns", ["conversation_id", "accepted_at"])
    op.create_table(
        "agent_runs",
        sa.Column("run_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("turn_id", sa.Uuid(), sa.ForeignKey("conversation_turns.turn_id"), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("plan", sa.JSON(), nullable=True),
        sa.Column("current_node", sa.String(length=64), nullable=True),
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checkpoint_thread_id", sa.String(length=128), nullable=False),
        sa.Column("budget_snapshot", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint("turn_id", "attempt_no", name="uq_agent_run_attempt"),
    )
    op.create_index("ix_agent_runs_turn", "agent_runs", ["turn_id"])
    op.create_index("ix_agent_runs_status", "agent_runs", ["status"])
    op.create_table(
        "outbox_events",
        sa.Column("outbox_event_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False),
        sa.Column("reference_type", sa.String(length=64), nullable=False),
        sa.Column("reference_id", sa.Uuid(), nullable=False),
        sa.Column("routing_key", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dispatch_error_code", sa.String(length=64), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_outbox_idempotency"),
    )
    op.create_index("ix_outbox_status_created", "outbox_events", ["status", "created_at"])
    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_conversation_message_mutation() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'conversation_messages are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER conversation_messages_immutable
          BEFORE UPDATE OR DELETE ON conversation_messages
          FOR EACH ROW EXECUTE FUNCTION reject_conversation_message_mutation();
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM conversation_messages)").scalar():
        raise RuntimeError("Refusing downgrade: conversation history exists")
    op.execute("DROP TRIGGER IF EXISTS conversation_messages_immutable ON conversation_messages")
    op.execute("DROP FUNCTION IF EXISTS reject_conversation_message_mutation()")
    op.drop_table("outbox_events")
    op.drop_table("agent_runs")
    op.drop_table("conversation_turns")
    op.drop_table("conversation_messages")
    op.drop_table("conversations")
    op.drop_table("cases")
