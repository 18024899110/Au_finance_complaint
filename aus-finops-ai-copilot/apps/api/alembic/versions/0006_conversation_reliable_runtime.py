"""Add durable Conversation, Run, event, and Outbox persistence.

Plan 01 consumed revisions 0003 through 0005 before Plan 02 implementation began. This
revision therefore follows 0005 while preserving the Plan 02 migration semantics.
"""

from __future__ import annotations

import hashlib
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None

RUNTIME_MIGRATION_BATCH = "conversation_reliable_runtime_schema"
RUNTIME_MIGRATION_CHECKSUM = hashlib.sha256(
    b"0006|conversation_reliable_runtime_schema|no_legacy_backfill"
).hexdigest()


def _uuid_default() -> sa.TextClause:
    return sa.text("uuid_generate_v4()")


def _timestamps() -> list[sa.Column[Any]]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def _create_conversation_tables() -> None:
    op.create_table(
        "conversations",
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=_uuid_default(),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.tenant_id"),
            nullable=False,
        ),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cases.case_id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("active_turn_id", postgresql.UUID(as_uuid=True)),
        sa.Column("summary_cursor", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_message_sequence", sa.Integer, nullable=False, server_default="1"),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('active', 'closed', 'archived')", name="ck_conversations_status"
        ),
        sa.CheckConstraint("summary_cursor >= 0", name="ck_conversations_summary_cursor"),
        sa.CheckConstraint(
            "next_message_sequence > 0", name="ck_conversations_next_message_sequence"
        ),
        sa.CheckConstraint("version > 0", name="ck_conversations_version"),
    )
    op.create_index("ix_conversations_tenant_status", "conversations", ["tenant_id", "status"])
    op.create_index("ix_conversations_tenant_case", "conversations", ["tenant_id", "case_id"])

    op.create_table(
        "conversation_messages",
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=_uuid_default(),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.tenant_id"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.conversation_id"),
            nullable=False,
        ),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True)),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("message_type", sa.String(40), nullable=False),
        sa.Column("content_ciphertext", postgresql.BYTEA, nullable=False),
        sa.Column("content_nonce", postgresql.BYTEA, nullable=False),
        sa.Column("content_key_version", sa.String(100), nullable=False),
        sa.Column("content_fingerprint", sa.String(128), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sequence_no", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("conversation_id", "sequence_no", name="uq_conversation_messages_sequence"),
        sa.CheckConstraint("role IN ('user', 'assistant', 'system')", name="ck_conversation_messages_role"),
        sa.CheckConstraint(
            "message_type IN ('initial_analysis_command', 'user_request', 'assistant_response', 'system_notice')",
            name="ck_conversation_messages_type",
        ),
        sa.CheckConstraint("sequence_no > 0", name="ck_conversation_messages_sequence"),
    )
    op.create_index(
        "ix_conversation_messages_tenant_conversation_sequence",
        "conversation_messages",
        ["tenant_id", "conversation_id", "sequence_no"],
    )
    op.create_index(
        "ix_conversation_messages_tenant_fingerprint",
        "conversation_messages",
        ["tenant_id", "content_fingerprint"],
    )

    op.create_table(
        "conversation_turns",
        sa.Column(
            "turn_id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=_uuid_default(),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.tenant_id"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.conversation_id"),
            nullable=False,
        ),
        sa.Column(
            "user_message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversation_messages.message_id"),
            nullable=False,
        ),
        sa.Column("turn_type", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="accepted"),
        sa.Column("client_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("terminal_run_id", postgresql.UUID(as_uuid=True)),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.UniqueConstraint(
            "conversation_id", "client_request_id", name="uq_conversation_turns_request"
        ),
        sa.CheckConstraint(
            "turn_type IN ('initial_analysis', 'pending_classification', 'draft_revision', "
            "'case_question', 'mixed_intent', 'manual_edit_validation')",
            name="ck_conversation_turns_type",
        ),
        sa.CheckConstraint(
            "status IN ('accepted', 'running', 'cancelling', 'completed', 'failed', 'cancelled')",
            name="ck_conversation_turns_status",
        ),
        sa.CheckConstraint("version > 0", name="ck_conversation_turns_version"),
    )
    op.create_index(
        "uq_conversation_turns_active",
        "conversation_turns",
        ["conversation_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('accepted', 'running', 'cancelling')"),
    )
    op.create_index(
        "ix_conversation_turns_tenant_conversation_status",
        "conversation_turns",
        ["tenant_id", "conversation_id", "status"],
    )
    op.create_foreign_key(
        "fk_conversations_active_turn",
        "conversations",
        "conversation_turns",
        ["active_turn_id"],
        ["turn_id"],
    )


def _create_run_tables() -> None:
    op.create_table(
        "agent_runs",
        sa.Column(
            "run_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.tenant_id"),
            nullable=False,
        ),
        sa.Column(
            "case_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cases.case_id"), nullable=False
        ),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.conversation_id"),
            nullable=False,
        ),
        sa.Column(
            "turn_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversation_turns.turn_id"),
            nullable=False,
        ),
        sa.Column("attempt_no", sa.Integer, nullable=False),
        sa.Column("retry_of_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("agent_runs.run_id")),
        sa.Column("client_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="queued"),
        sa.Column("turn_type", sa.String(40), nullable=False),
        sa.Column("validated_plan_ref", postgresql.UUID(as_uuid=True)),
        sa.Column("current_node", sa.String(100)),
        sa.Column("lease_owner", sa.String(200)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("checkpoint_thread_id", sa.String(100), nullable=False),
        sa.Column("budget_snapshot_ref", postgresql.UUID(as_uuid=True)),
        sa.Column(
            "triggered_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.user_id"),
            nullable=False,
        ),
        sa.Column(
            "triggered_by_membership_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenant_memberships.membership_id"),
        ),
        sa.Column(
            "actor_roles_snapshot",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("error_code", sa.String(100)),
        sa.Column("error_details_ref", postgresql.UUID(as_uuid=True)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        *_timestamps(),
        sa.UniqueConstraint("turn_id", "attempt_no", name="uq_agent_runs_turn_attempt"),
        sa.UniqueConstraint("turn_id", "client_request_id", name="uq_agent_runs_turn_request"),
        sa.CheckConstraint("attempt_no > 0", name="ck_agent_runs_attempt"),
        sa.CheckConstraint(
            "status IN ('queued', 'leased', 'running', 'cancelling', 'interrupted', "
            "'awaiting_human', 'completed', 'failed', 'cancelled', 'resource_limit_reached')",
            name="ck_agent_runs_status",
        ),
        sa.CheckConstraint(
            "turn_type IN ('initial_analysis', 'pending_classification', 'draft_revision', "
            "'case_question', 'mixed_intent', 'manual_edit_validation')",
            name="ck_agent_runs_turn_type",
        ),
        sa.CheckConstraint("version > 0", name="ck_agent_runs_version"),
        sa.CheckConstraint(
            "(lease_owner IS NULL) = (lease_expires_at IS NULL)",
            name="ck_agent_runs_lease_pair",
        ),
        sa.CheckConstraint(
            "heartbeat_at IS NULL OR lease_owner IS NOT NULL", name="ck_agent_runs_heartbeat_lease"
        ),
        sa.CheckConstraint(
            "checkpoint_thread_id = run_id::text", name="ck_agent_runs_checkpoint_thread"
        ),
    )
    op.create_index("ix_agent_runs_tenant_status", "agent_runs", ["tenant_id", "status"])
    op.create_index("ix_agent_runs_tenant_case", "agent_runs", ["tenant_id", "case_id"])
    op.create_index(
        "ix_agent_runs_tenant_conversation_turn", "agent_runs", ["tenant_id", "conversation_id", "turn_id"]
    )
    op.create_index(
        "ix_agent_runs_lease_expiry",
        "agent_runs",
        ["lease_expires_at"],
        postgresql_where=sa.text("lease_expires_at IS NOT NULL"),
    )
    op.create_foreign_key(
        "fk_conversation_turns_terminal_run",
        "conversation_turns",
        "agent_runs",
        ["terminal_run_id"],
        ["run_id"],
    )

    op.create_table(
        "run_operations",
        sa.Column(
            "operation_id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=_uuid_default(),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.tenant_id"),
            nullable=False,
        ),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_runs.run_id"),
            nullable=False,
        ),
        sa.Column("node_id", sa.String(100), nullable=False),
        sa.Column("operation_key", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("result_type", sa.String(100)),
        sa.Column("result_id", postgresql.UUID(as_uuid=True)),
        sa.Column("result_version", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("run_id", "node_id", "operation_key", name="uq_run_operations_key"),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="ck_run_operations_status",
        ),
        sa.CheckConstraint(
            "result_version IS NULL OR result_version > 0", name="ck_run_operations_result_version"
        ),
    )
    op.create_index("ix_run_operations_tenant_run", "run_operations", ["tenant_id", "run_id"])

    op.create_table(
        "runtime_interrupts",
        sa.Column(
            "interrupt_id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=_uuid_default(),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.tenant_id"),
            nullable=False,
        ),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_runs.run_id"),
            nullable=False,
        ),
        sa.Column("interrupt_type", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("domain_task_type", sa.String(100), nullable=False),
        sa.Column("domain_task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("required_permission", sa.String(100), nullable=False),
        sa.Column("resolution_type", sa.String(100)),
        sa.Column("resolution_id", postgresql.UUID(as_uuid=True)),
        sa.Column("resolved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.user_id")),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.CheckConstraint(
            "status IN ('open', 'resolved', 'cancelled', 'superseded')",
            name="ck_runtime_interrupts_status",
        ),
        sa.CheckConstraint("version > 0", name="ck_runtime_interrupts_version"),
    )
    op.create_index("ix_runtime_interrupts_tenant_run", "runtime_interrupts", ["tenant_id", "run_id"])
    op.create_index(
        "uq_runtime_interrupts_open",
        "runtime_interrupts",
        ["run_id", "interrupt_type", "domain_task_type", "domain_task_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )


def _create_event_and_outbox_tables() -> None:
    op.create_table(
        "run_events",
        sa.Column("event_id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.tenant_id"),
            nullable=False,
        ),
        sa.Column(
            "case_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cases.case_id"), nullable=False
        ),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.conversation_id"),
            nullable=False,
        ),
        sa.Column(
            "turn_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversation_turns.turn_id"),
            nullable=False,
        ),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_runs.run_id"),
            nullable=False,
        ),
        sa.Column("event_key", sa.String(200), nullable=False, unique=True),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("schema_version", sa.String(40), nullable=False),
        sa.Column("visibility", sa.String(40), nullable=False),
        sa.Column("payload", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_run_events_tenant_run_cursor", "run_events", ["tenant_id", "run_id", "event_id"])
    op.create_index(
        "ix_run_events_tenant_conversation_cursor",
        "run_events",
        ["tenant_id", "conversation_id", "event_id"],
    )

    op.create_table(
        "outbox_events",
        sa.Column(
            "outbox_event_id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=_uuid_default(),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.tenant_id"),
            nullable=False,
        ),
        sa.Column("aggregate_type", sa.String(100), nullable=False),
        sa.Column("aggregate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("reference_type", sa.String(100), nullable=False),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("routing_key", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("idempotency_key", sa.String(200), nullable=False, unique=True),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("dispatch_attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("lease_owner", sa.String(200)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("last_error_code", sa.String(100)),
        sa.Column("dispatched_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('pending', 'leased', 'dispatched', 'dead_letter')",
            name="ck_outbox_events_status",
        ),
        sa.CheckConstraint("dispatch_attempts >= 0", name="ck_outbox_events_attempts"),
        sa.CheckConstraint(
            "(lease_owner IS NULL) = (lease_expires_at IS NULL)",
            name="ck_outbox_events_lease_pair",
        ),
        sa.CheckConstraint(
            "(reference_type = 'agent_run' AND routing_key IN ('agent_interactive', 'agent_background')) "
            "OR (reference_type = 'attachment_processing_job' AND routing_key = 'attachment_processing') "
            "OR (reference_type = 'search_index_job' AND routing_key = 'milvus_index')",
            name="ck_outbox_events_reference_routing",
        ),
    )
    op.create_index(
        "ix_outbox_events_ready",
        "outbox_events",
        ["available_at", "outbox_event_id"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index("ix_outbox_events_tenant_status", "outbox_events", ["tenant_id", "status"])


def _create_append_only_triggers() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_runtime_append_only_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is immutable', TG_TABLE_NAME;
        END;
        $$;
        """
    )
    for table_name in ("conversation_messages", "conversation_summaries", "run_events"):
        op.execute(
            f"CREATE TRIGGER {table_name}_immutable BEFORE UPDATE OR DELETE ON {table_name} "
            "FOR EACH ROW EXECUTE FUNCTION prevent_runtime_append_only_mutation()"
        )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_completed_run_operation_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status = 'completed' THEN
                RAISE EXCEPTION 'run_operations is immutable after completion';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER run_operations_completed_immutable
        BEFORE UPDATE OR DELETE ON run_operations
        FOR EACH ROW EXECUTE FUNCTION prevent_completed_run_operation_mutation()
        """
    )


def _create_summary_table() -> None:
    op.create_table(
        "conversation_summaries",
        sa.Column(
            "summary_id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=_uuid_default(),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.tenant_id"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.conversation_id"),
            nullable=False,
        ),
        sa.Column("from_sequence_no", sa.Integer, nullable=False),
        sa.Column("to_sequence_no", sa.Integer, nullable=False),
        sa.Column("schema_version", sa.String(40), nullable=False),
        sa.Column("structured_ciphertext", postgresql.BYTEA, nullable=False),
        sa.Column("structured_nonce", postgresql.BYTEA, nullable=False),
        sa.Column("structured_key_version", sa.String(100), nullable=False),
        sa.Column("natural_ciphertext", postgresql.BYTEA, nullable=False),
        sa.Column("natural_nonce", postgresql.BYTEA, nullable=False),
        sa.Column("natural_key_version", sa.String(100), nullable=False),
        sa.Column("source_message_fingerprints", postgresql.JSONB, nullable=False),
        sa.Column(
            "created_by_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_runs.run_id"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("from_sequence_no > 0", name="ck_conversation_summaries_from_sequence"),
        sa.CheckConstraint(
            "to_sequence_no >= from_sequence_no", name="ck_conversation_summaries_sequence_range"
        ),
    )
    op.create_index(
        "ix_conversation_summaries_tenant_conversation_range",
        "conversation_summaries",
        ["tenant_id", "conversation_id", "from_sequence_no", "to_sequence_no"],
    )


def _record_migration() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.text(
            """
            INSERT INTO migration_runs
            (revision, batch_key, input_count, output_count, checksum, status, details)
            VALUES (:revision, :batch_key, 0, 0, :checksum, 'completed',
                    '{"legacy_backfill": false}'::jsonb)
            ON CONFLICT (revision, batch_key) DO NOTHING
            """
        ),
        {
            "revision": revision,
            "batch_key": RUNTIME_MIGRATION_BATCH,
            "checksum": RUNTIME_MIGRATION_CHECKSUM,
        },
    )


def upgrade() -> None:
    _create_conversation_tables()
    _create_run_tables()
    _create_summary_table()
    _create_event_and_outbox_tables()
    _create_append_only_triggers()
    _record_migration()


def _guard_downgrade() -> None:
    connection = op.get_bind()
    has_runtime_data = connection.execute(
        sa.text(
            """
            SELECT EXISTS (
                SELECT 1 FROM conversations
                UNION ALL SELECT 1 FROM conversation_messages
                UNION ALL SELECT 1 FROM conversation_turns
                UNION ALL SELECT 1 FROM conversation_summaries
                UNION ALL SELECT 1 FROM agent_runs
                UNION ALL SELECT 1 FROM run_operations
                UNION ALL SELECT 1 FROM runtime_interrupts
                UNION ALL SELECT 1 FROM run_events
                UNION ALL SELECT 1 FROM outbox_events
            )
            """
        )
    ).scalar_one()
    if has_runtime_data:
        raise RuntimeError("refuse downgrade: Conversation or runtime data exists")


def downgrade() -> None:
    _guard_downgrade()
    op.execute("DROP TRIGGER IF EXISTS run_operations_completed_immutable ON run_operations")
    op.execute("DROP FUNCTION IF EXISTS prevent_completed_run_operation_mutation()")
    for table_name in ("conversation_messages", "conversation_summaries", "run_events"):
        op.execute(f"DROP TRIGGER IF EXISTS {table_name}_immutable ON {table_name}")
    op.execute("DROP FUNCTION IF EXISTS prevent_runtime_append_only_mutation()")

    op.drop_index("ix_outbox_events_tenant_status", table_name="outbox_events")
    op.drop_index("ix_outbox_events_ready", table_name="outbox_events")
    op.drop_table("outbox_events")
    op.drop_index("ix_run_events_tenant_conversation_cursor", table_name="run_events")
    op.drop_index("ix_run_events_tenant_run_cursor", table_name="run_events")
    op.drop_table("run_events")
    op.drop_index("ix_conversation_summaries_tenant_conversation_range", table_name="conversation_summaries")
    op.drop_table("conversation_summaries")
    op.drop_index("uq_runtime_interrupts_open", table_name="runtime_interrupts")
    op.drop_index("ix_runtime_interrupts_tenant_run", table_name="runtime_interrupts")
    op.drop_table("runtime_interrupts")
    op.drop_index("ix_run_operations_tenant_run", table_name="run_operations")
    op.drop_table("run_operations")
    op.drop_constraint("fk_conversation_turns_terminal_run", "conversation_turns", type_="foreignkey")
    op.drop_index("ix_agent_runs_lease_expiry", table_name="agent_runs")
    op.drop_index("ix_agent_runs_tenant_conversation_turn", table_name="agent_runs")
    op.drop_index("ix_agent_runs_tenant_case", table_name="agent_runs")
    op.drop_index("ix_agent_runs_tenant_status", table_name="agent_runs")
    op.drop_table("agent_runs")
    op.drop_constraint("fk_conversations_active_turn", "conversations", type_="foreignkey")
    op.drop_index("ix_conversation_turns_tenant_conversation_status", table_name="conversation_turns")
    op.drop_index("uq_conversation_turns_active", table_name="conversation_turns")
    op.drop_table("conversation_turns")
    op.drop_index("ix_conversation_messages_tenant_fingerprint", table_name="conversation_messages")
    op.drop_index("ix_conversation_messages_tenant_conversation_sequence", table_name="conversation_messages")
    op.drop_table("conversation_messages")
    op.drop_index("ix_conversations_tenant_case", table_name="conversations")
    op.drop_index("ix_conversations_tenant_status", table_name="conversations")
    op.drop_table("conversations")
    op.get_bind().execute(
        sa.text("DELETE FROM migration_runs WHERE revision = :revision AND batch_key = :batch_key"),
        {"revision": revision, "batch_key": RUNTIME_MIGRATION_BATCH},
    )
