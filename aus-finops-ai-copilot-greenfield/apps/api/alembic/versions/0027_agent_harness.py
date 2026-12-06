"""Add append-only persistence for the six-Agent harness.

Revision ID: 0027_agent_harness
Revises: 0026_official_validators

The ledger deliberately persists references, fingerprints and safe counters only.
Protected conversation summaries are the sole encrypted content payload in this revision.
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0027_agent_harness"
down_revision = "0026_official_validators"
branch_labels = None
depends_on = None

UUID = sa.Uuid()
NOW = sa.text("CURRENT_TIMESTAMP")


def _id(name: str) -> sa.Column[Any]:
    return sa.Column(name, UUID, primary_key=True, nullable=False)


def _timestamp(name: str = "created_at") -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=NOW)


def _append_only(table_name: str) -> None:
    op.execute(
        f"CREATE TRIGGER {table_name}_append_only BEFORE UPDATE OR DELETE ON {table_name} "
        "FOR EACH ROW EXECUTE FUNCTION reject_agent_harness_mutation()"
    )


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_conversations_tenant_conversation",
        "conversations",
        ["tenant_id", "conversation_id"],
    )
    op.add_column("agent_runs", sa.Column("validated_plan_id", UUID, nullable=True))
    op.add_column(
        "agent_runs", sa.Column("runtime_configuration_bundle_hash", sa.String(64), nullable=True)
    )
    op.add_column("agent_runs", sa.Column("budget_account_id", UUID, nullable=True))
    op.add_column("agent_runs", sa.Column("terminal_result_type", sa.String(64), nullable=True))
    op.add_column("agent_runs", sa.Column("terminal_result_id", UUID, nullable=True))
    op.add_column("agent_runs", sa.Column("terminal_result_version", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_agent_runs_terminal_result_ref",
        "agent_runs",
        "(terminal_result_type IS NULL AND terminal_result_id IS NULL AND terminal_result_version IS NULL) "
        "OR (terminal_result_type IS NOT NULL AND terminal_result_id IS NOT NULL "
        "AND terminal_result_version > 0)",
    )

    op.create_table(
        "agent_plan_versions",
        _id("plan_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("plan_version", sa.Integer(), nullable=False),
        sa.Column("parent_plan_id", UUID, nullable=True),
        sa.Column("turn_intents", sa.JSON(), nullable=False),
        sa.Column("ordered_steps", sa.JSON(), nullable=False),
        sa.Column("step_count", sa.Integer(), nullable=False),
        sa.Column("graph_configuration_id", UUID, nullable=False),
        sa.Column("prompt_bundle_id", UUID, nullable=False),
        sa.Column("model_policy_id", UUID, nullable=False),
        sa.Column("budget_policy_id", UUID, nullable=False),
        sa.Column("context_policy_id", UUID, nullable=False),
        sa.Column("tool_policy_id", UUID, nullable=False),
        sa.Column("capability_activation_id", UUID, nullable=False),
        sa.Column("configuration_bundle_hash", sa.String(64), nullable=False),
        sa.Column("validation_status", sa.String(32), nullable=False),
        sa.Column("validation_hash", sa.String(64), nullable=False),
        sa.Column("replan_reason_code", sa.String(64), nullable=True),
        _timestamp(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_agent_plans_tenant_run",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "parent_plan_id"],
            ["agent_plan_versions.tenant_id", "agent_plan_versions.plan_id"],
            name="fk_agent_plans_tenant_parent",
        ),
        sa.CheckConstraint("plan_version > 0", name="ck_agent_plans_version"),
        sa.CheckConstraint("step_count > 0", name="ck_agent_plans_step_count"),
        sa.CheckConstraint("validation_status = 'validated'", name="ck_agent_plans_validated"),
        sa.CheckConstraint(
            "json_typeof(turn_intents) = 'array' AND json_array_length(turn_intents) > 0",
            name="ck_agent_plans_intents",
        ),
        sa.CheckConstraint(
            "json_typeof(ordered_steps) = 'array' AND json_array_length(ordered_steps) = step_count",
            name="ck_agent_plans_steps",
        ),
        sa.UniqueConstraint("tenant_id", "plan_id", name="uq_agent_plans_tenant_plan"),
        sa.UniqueConstraint("tenant_id", "run_id", "plan_version", name="uq_agent_plans_run_version"),
    )
    op.create_index("ix_agent_plans_tenant_run", "agent_plan_versions", ["tenant_id", "run_id"])

    op.create_table(
        "agent_budget_accounts",
        _id("budget_account_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("budget_policy_id", UUID, nullable=False),
        sa.Column("limits_hash", sa.String(64), nullable=False),
        sa.Column("model_calls_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_tokens_used", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("output_tokens_used", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("tool_calls_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("graph_nodes_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retrieval_attempts_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("draft_repairs_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("wall_time_ms_used", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("context_tokens_used", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        _timestamp(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_agent_budget_accounts_tenant_run",
        ),
        sa.CheckConstraint(
            "model_calls_used >= 0 AND input_tokens_used >= 0 AND output_tokens_used >= 0 "
            "AND tool_calls_used >= 0 AND graph_nodes_used >= 0 AND retrieval_attempts_used >= 0 "
            "AND draft_repairs_used >= 0 AND wall_time_ms_used >= 0 AND context_tokens_used >= 0 "
            "AND version > 0",
            name="ck_agent_budget_accounts_counters",
        ),
        sa.UniqueConstraint("tenant_id", "budget_account_id", name="uq_agent_budget_accounts_tenant"),
        sa.UniqueConstraint("tenant_id", "run_id", name="uq_agent_budget_account_run"),
    )
    op.create_index(
        "ix_agent_budget_accounts_tenant_run", "agent_budget_accounts", ["tenant_id", "run_id"]
    )

    op.create_table(
        "agent_budget_events",
        _id("budget_event_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("budget_account_id", UUID, nullable=False),
        sa.Column("operation_id", UUID, nullable=False),
        sa.Column("dimension", sa.String(32), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("before_value", sa.BigInteger(), nullable=False),
        sa.Column("after_value", sa.BigInteger(), nullable=False),
        sa.Column("agent_name", sa.String(32), nullable=False),
        sa.Column("node_id", sa.String(64), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=False),
        sa.Column("exhausted", sa.Boolean(), nullable=False),
        _timestamp(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "budget_account_id"],
            ["agent_budget_accounts.tenant_id", "agent_budget_accounts.budget_account_id"],
            name="fk_agent_budget_events_tenant_account",
        ),
        sa.CheckConstraint(
            "amount > 0 AND before_value >= 0 AND after_value >= 0",
            name="ck_agent_budget_events_values",
        ),
        sa.CheckConstraint(
            "(accepted AND after_value = before_value + amount) "
            "OR (NOT accepted AND after_value = before_value)",
            name="ck_agent_budget_events_transition",
        ),
        sa.UniqueConstraint("operation_id", name="uq_agent_budget_events_operation"),
    )
    op.create_index(
        "ix_agent_budget_events_tenant_account", "agent_budget_events", ["tenant_id", "budget_account_id"]
    )

    op.create_table(
        "agent_context_manifests",
        _id("context_manifest_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("agent_name", sa.String(32), nullable=False),
        sa.Column("node_id", sa.String(64), nullable=False),
        sa.Column("call_id", UUID, nullable=False),
        sa.Column("prompt_bundle_id", UUID, nullable=False),
        sa.Column("context_policy_id", UUID, nullable=False),
        sa.Column("tokenizer_version", sa.String(128), nullable=False),
        sa.Column("reference_count", sa.Integer(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("manifest_hash", sa.String(64), nullable=False),
        _timestamp(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_agent_context_manifests_tenant_run",
        ),
        sa.CheckConstraint("reference_count >= 0 AND token_count >= 0", name="ck_agent_context_counts"),
        sa.UniqueConstraint(
            "tenant_id", "context_manifest_id", name="uq_agent_context_manifests_tenant"
        ),
        sa.UniqueConstraint("tenant_id", "run_id", "call_id", name="uq_agent_context_manifest_call"),
    )
    op.create_table(
        "agent_context_manifest_entries",
        _id("context_manifest_entry_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("context_manifest_id", UUID, nullable=False),
        sa.Column("entry_number", sa.Integer(), nullable=False),
        sa.Column("object_type", sa.String(64), nullable=False),
        sa.Column("object_id", UUID, nullable=False),
        sa.Column("object_version", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("source_boundary", sa.String(64), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        _timestamp(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "context_manifest_id"],
            ["agent_context_manifests.tenant_id", "agent_context_manifests.context_manifest_id"],
            name="fk_agent_context_entries_tenant_manifest",
        ),
        sa.CheckConstraint(
            "entry_number > 0 AND object_version > 0 AND token_count >= 0",
            name="ck_agent_context_entries_values",
        ),
        sa.UniqueConstraint(
            "tenant_id", "context_manifest_id", "entry_number", name="uq_agent_context_entry_number"
        ),
    )
    op.create_index(
        "ix_agent_context_entries_tenant_manifest",
        "agent_context_manifest_entries",
        ["tenant_id", "context_manifest_id"],
    )

    for table_name, config_columns, status_values in (
        (
            "agent_model_invocations",
            (
                sa.Column("model_policy_id", UUID, nullable=False),
                sa.Column("primary_model_configuration_id", UUID, nullable=False),
                sa.Column("fallback_model_configuration_id", UUID, nullable=True),
                sa.Column("prompt_bundle_id", UUID, nullable=False),
                sa.Column("context_manifest_id", UUID, nullable=False),
                sa.Column("output_schema_name", sa.String(128), nullable=False),
                sa.Column("output_schema_version", sa.String(64), nullable=False),
                sa.Column("actual_provider_id", sa.String(128), nullable=True),
                sa.Column("actual_deployment_id", sa.String(256), nullable=True),
                sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
                sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
                sa.Column("corrected_schema_once", sa.Boolean(), nullable=False, server_default=sa.false()),
                sa.Column("used_fallback", sa.Boolean(), nullable=False, server_default=sa.false()),
                sa.Column("input_fingerprint", sa.String(128), nullable=False),
                sa.Column("output_fingerprint", sa.String(128), nullable=True),
                sa.Column("latency_ms", sa.BigInteger(), nullable=True),
                sa.Column("cost_class", sa.String(64), nullable=True),
            ),
            "'started', 'completed', 'failed', 'cancelled'",
        ),
        (
            "agent_tool_invocations",
            (
                sa.Column("tool_name", sa.String(128), nullable=False),
                sa.Column("input_schema_name", sa.String(128), nullable=False),
                sa.Column("output_schema_name", sa.String(128), nullable=False),
                sa.Column("tool_policy_id", UUID, nullable=False),
                sa.Column("tool_configuration_id", UUID, nullable=False),
                sa.Column("argument_fingerprint", sa.String(128), nullable=False),
                sa.Column("result_fingerprint", sa.String(128), nullable=True),
                sa.Column("result_reference_count", sa.Integer(), nullable=False, server_default="0"),
                sa.Column("timeout_ms", sa.Integer(), nullable=True),
                sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
            ),
            "'started', 'completed', 'not_configured', 'capability_not_active', 'failed'",
        ),
    ):
        op.create_table(
            table_name,
            _id("invocation_event_id"),
            sa.Column("invocation_id", UUID, nullable=False),
            sa.Column("tenant_id", UUID, nullable=False),
            sa.Column("run_id", UUID, nullable=False),
            sa.Column("operation_id", UUID, nullable=True),
            sa.Column("call_id", UUID, nullable=False),
            sa.Column("agent_name", sa.String(32), nullable=False),
            sa.Column("node_id", sa.String(64), nullable=False),
            sa.Column("phase", sa.String(16), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            *config_columns,
            sa.Column("reason_code", sa.String(64), nullable=True),
            _timestamp(),
            sa.ForeignKeyConstraint(
                ["tenant_id", "run_id"],
                ["agent_runs.tenant_id", "agent_runs.run_id"],
                name=f"fk_{table_name}_tenant_run",
            ),
            sa.CheckConstraint("phase IN ('started', 'finished')", name=f"ck_{table_name}_phase"),
            sa.CheckConstraint(
                f"status IN ({status_values})", name=f"ck_{table_name}_status"
            ),
            sa.CheckConstraint(
                "(phase = 'started' AND status = 'started' AND operation_id IS NOT NULL) "
                "OR (phase = 'finished' AND status <> 'started' AND operation_id IS NULL)",
                name=f"ck_{table_name}_event_shape",
            ),
            sa.UniqueConstraint("operation_id", name=f"uq_{table_name}_operation"),
            sa.UniqueConstraint(
                "tenant_id", "run_id", "invocation_id", "phase", name=f"uq_{table_name}_phase"
            ),
        )
        op.create_index(
            f"ix_{table_name}_tenant_run_call", table_name, ["tenant_id", "run_id", "call_id"]
        )

    op.create_table(
        "conversation_summaries",
        _id("summary_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("conversation_id", UUID, nullable=False),
        sa.Column("summary_version", sa.Integer(), nullable=False),
        sa.Column("first_message_id", UUID, nullable=False),
        sa.Column("last_message_id", UUID, nullable=False),
        sa.Column("first_sequence_no", sa.Integer(), nullable=False),
        sa.Column("last_sequence_no", sa.Integer(), nullable=False),
        sa.Column("source_message_manifest", sa.JSON(), nullable=False),
        sa.Column("structured_payload_ciphertext", sa.Text(), nullable=False),
        sa.Column("natural_payload_ciphertext", sa.Text(), nullable=False),
        sa.Column("content_key_ref", sa.String(256), nullable=False),
        sa.Column("summary_schema_version", sa.String(64), nullable=False),
        sa.Column("model_policy_id", UUID, nullable=False),
        sa.Column("prompt_bundle_id", UUID, nullable=False),
        sa.Column("summary_hash", sa.String(64), nullable=False),
        sa.Column("supersedes_summary_id", UUID, nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        _timestamp(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "conversation_id"],
            ["conversations.tenant_id", "conversations.conversation_id"],
            name="fk_conversation_summaries_tenant_conversation",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "supersedes_summary_id"],
            ["conversation_summaries.tenant_id", "conversation_summaries.summary_id"],
            name="fk_conversation_summaries_tenant_supersedes",
        ),
        sa.CheckConstraint("summary_version > 0", name="ck_conversation_summaries_version"),
        sa.CheckConstraint(
            "first_sequence_no > 0 AND last_sequence_no >= first_sequence_no",
            name="ck_conversation_summaries_range",
        ),
        sa.CheckConstraint("status IN ('active', 'superseded')", name="ck_conversation_summaries_status"),
        sa.UniqueConstraint("tenant_id", "summary_id", name="uq_conversation_summaries_tenant"),
        sa.UniqueConstraint(
            "tenant_id", "conversation_id", "summary_version", name="uq_conversation_summary_version"
        ),
    )
    op.create_index(
        "uq_active_conversation_summary_range",
        "conversation_summaries",
        ["tenant_id", "conversation_id", "first_sequence_no", "last_sequence_no"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "ix_conversation_summaries_tenant_conversation",
        "conversation_summaries",
        ["tenant_id", "conversation_id", "last_sequence_no"],
    )

    op.create_table(
        "case_fact_scans",
        _id("fact_scan_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("scan_mode", sa.String(16), nullable=False),
        sa.Column("expected_case_version", sa.Integer(), nullable=False),
        sa.Column("source_manifest_hash", sa.String(64), nullable=False),
        sa.Column("field_coverage", sa.JSON(), nullable=False),
        sa.Column("source_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("covered_source_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("proposal_result_type", sa.String(64), nullable=True),
        sa.Column("proposal_result_id", UUID, nullable=True),
        sa.Column("proposal_result_version", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="open"),
        sa.Column("configuration_bundle_hash", sa.String(64), nullable=False),
        _timestamp(),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.case_id"],
            name="fk_case_fact_scans_tenant_case",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_case_fact_scans_tenant_run",
        ),
        sa.CheckConstraint("scan_mode IN ('full', 'incremental', 'targeted')", name="ck_case_fact_scans_mode"),
        sa.CheckConstraint("expected_case_version > 0", name="ck_case_fact_scans_case_version"),
        sa.CheckConstraint(
            "source_count >= 0 AND covered_source_count >= 0 AND covered_source_count <= source_count",
            name="ck_case_fact_scans_coverage",
        ),
        sa.CheckConstraint(
            "(proposal_result_type IS NULL AND proposal_result_id IS NULL AND proposal_result_version IS NULL) "
            "OR (proposal_result_type IS NOT NULL AND proposal_result_id IS NOT NULL "
            "AND proposal_result_version > 0)",
            name="ck_case_fact_scans_result_ref",
        ),
        sa.CheckConstraint("status IN ('open', 'completed', 'cancelled')", name="ck_case_fact_scans_status"),
        sa.UniqueConstraint("tenant_id", "fact_scan_id", name="uq_case_fact_scans_tenant"),
    )
    op.create_index(
        "uq_open_full_case_fact_scan",
        "case_fact_scans",
        ["tenant_id", "case_id"],
        unique=True,
        postgresql_where=sa.text("scan_mode = 'full' AND status = 'open'"),
    )
    op.create_index(
        "ix_case_fact_scans_tenant_case", "case_fact_scans", ["tenant_id", "case_id", "status"]
    )
    op.create_table(
        "case_fact_scan_sources",
        _id("fact_scan_source_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("fact_scan_id", UUID, nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("batch_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("coverage_status", sa.String(32), nullable=False),
        _timestamp(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fact_scan_id"],
            ["case_fact_scans.tenant_id", "case_fact_scans.fact_scan_id"],
            name="fk_case_fact_scan_sources_tenant_scan",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["evidence_sources.tenant_id", "evidence_sources.source_id"],
            name="fk_case_fact_scan_sources_tenant_source",
        ),
        sa.CheckConstraint("page_count >= 0 AND batch_count >= 0", name="ck_case_fact_scan_sources_counts"),
        sa.UniqueConstraint(
            "tenant_id", "fact_scan_id", "source_id", "source_version_id",
            name="uq_case_fact_scan_source_version",
        ),
    )
    op.create_index(
        "ix_case_fact_scan_sources_tenant_scan",
        "case_fact_scan_sources",
        ["tenant_id", "fact_scan_id"],
    )
    op.create_table(
        "case_fact_current_manifests",
        _id("current_manifest_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("fact_scan_id", UUID, nullable=False),
        sa.Column("source_manifest_hash", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.case_id"],
            name="fk_case_fact_current_tenant_case",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fact_scan_id"],
            ["case_fact_scans.tenant_id", "case_fact_scans.fact_scan_id"],
            name="fk_case_fact_current_tenant_scan",
        ),
        sa.CheckConstraint("version > 0", name="ck_case_fact_current_version"),
        sa.UniqueConstraint("tenant_id", "case_id", name="uq_case_fact_current_case"),
    )

    op.create_foreign_key(
        "fk_agent_runs_validated_plan",
        "agent_runs",
        "agent_plan_versions",
        ["tenant_id", "validated_plan_id"],
        ["tenant_id", "plan_id"],
    )
    op.create_foreign_key(
        "fk_agent_runs_budget_account",
        "agent_runs",
        "agent_budget_accounts",
        ["tenant_id", "budget_account_id"],
        ["tenant_id", "budget_account_id"],
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_agent_harness_mutation() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    for table_name in (
        "agent_plan_versions",
        "agent_budget_events",
        "agent_context_manifests",
        "agent_context_manifest_entries",
        "agent_model_invocations",
        "agent_tool_invocations",
        "case_fact_scan_sources",
    ):
        _append_only(table_name)

    op.execute(
        """
        CREATE OR REPLACE FUNCTION validate_conversation_summary_insert() RETURNS trigger AS $$
        DECLARE first_conversation uuid;
        DECLARE last_conversation uuid;
        DECLARE first_sequence integer;
        DECLARE last_sequence integer;
        DECLARE next_version integer;
        BEGIN
          SELECT conversation_id, sequence_no INTO first_conversation, first_sequence
          FROM conversation_messages WHERE message_id = NEW.first_message_id;
          SELECT conversation_id, sequence_no INTO last_conversation, last_sequence
          FROM conversation_messages WHERE message_id = NEW.last_message_id;
          IF first_conversation IS NULL OR last_conversation IS NULL
             OR first_conversation <> NEW.conversation_id OR last_conversation <> NEW.conversation_id
             OR first_sequence <> NEW.first_sequence_no OR last_sequence <> NEW.last_sequence_no
             OR first_sequence > last_sequence THEN
            RAISE EXCEPTION 'conversation summary source range is invalid';
          END IF;
          SELECT COALESCE(MAX(summary_version), 0) + 1 INTO next_version
          FROM conversation_summaries
          WHERE tenant_id = NEW.tenant_id AND conversation_id = NEW.conversation_id;
          IF NEW.summary_version <> next_version THEN
            RAISE EXCEPTION 'conversation summary version must be monotonic';
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER conversation_summaries_validate_insert BEFORE INSERT ON conversation_summaries "
        "FOR EACH ROW EXECUTE FUNCTION validate_conversation_summary_insert()"
    )
    _append_only("conversation_summaries")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION validate_case_fact_scan_completion() RETURNS trigger AS $$
        BEGIN
          IF TG_OP = 'DELETE' AND OLD.status = 'completed' THEN
            RAISE EXCEPTION 'completed case fact scans are immutable';
          END IF;
          IF TG_OP = 'UPDATE' AND OLD.status = 'completed' THEN
            RAISE EXCEPTION 'completed case fact scans are immutable';
          END IF;
          IF TG_OP = 'UPDATE' AND NEW.status = 'completed' AND OLD.status <> 'completed'
             AND NEW.scan_mode = 'full' AND EXISTS (
               SELECT 1
               FROM evidence_sources source
               WHERE source.scope_kind = 'tenant'
                 AND source.tenant_id = NEW.tenant_id
                 AND source.case_id = NEW.case_id
                 AND source.lifecycle_status = 'active'
                 AND source.current_source_version_id IS NOT NULL
                 AND NOT EXISTS (
                   SELECT 1
                   FROM case_fact_scan_sources covered
                   WHERE covered.tenant_id = NEW.tenant_id
                     AND covered.fact_scan_id = NEW.fact_scan_id
                     AND covered.source_id = source.source_id
                     AND covered.source_version_id = source.current_source_version_id
                 )
             ) THEN
            RAISE EXCEPTION 'completed full case fact scan is missing a current source';
          END IF;
          RETURN COALESCE(NEW, OLD);
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER case_fact_scans_completed_immutable BEFORE UPDATE OR DELETE ON case_fact_scans "
        "FOR EACH ROW EXECUTE FUNCTION validate_case_fact_scan_completion()"
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION validate_case_fact_current_manifest() RETURNS trigger AS $$
        BEGIN
          IF NOT EXISTS (
            SELECT 1 FROM case_fact_scans scan
            WHERE scan.tenant_id = NEW.tenant_id
              AND scan.case_id = NEW.case_id
              AND scan.fact_scan_id = NEW.fact_scan_id
              AND scan.scan_mode = 'full'
              AND scan.status = 'completed'
              AND scan.source_manifest_hash = NEW.source_manifest_hash
          ) THEN
            RAISE EXCEPTION 'current case fact manifest requires a completed full scan';
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER case_fact_current_manifests_validate BEFORE INSERT OR UPDATE "
        "ON case_fact_current_manifests FOR EACH ROW "
        "EXECUTE FUNCTION validate_case_fact_current_manifest()"
    )


def downgrade() -> None:
    bind = op.get_bind()
    ledger_tables = (
        "agent_plan_versions",
        "agent_budget_accounts",
        "agent_budget_events",
        "agent_context_manifests",
        "agent_context_manifest_entries",
        "agent_model_invocations",
        "agent_tool_invocations",
        "conversation_summaries",
        "case_fact_scans",
        "case_fact_scan_sources",
        "case_fact_current_manifests",
    )
    for table_name in ledger_tables:
        if bind.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table_name})")).scalar():
            raise RuntimeError(f"Refusing downgrade: {table_name} contains durable harness records")
    if bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = 'checkpoints')"
        )
    ).scalar() and bind.execute(sa.text("SELECT EXISTS (SELECT 1 FROM checkpoints)")).scalar():
        raise RuntimeError("Refusing downgrade: checkpoints exist")

    op.execute("DROP TRIGGER IF EXISTS case_fact_current_manifests_validate ON case_fact_current_manifests")
    op.execute("DROP FUNCTION IF EXISTS validate_case_fact_current_manifest()")
    op.execute("DROP TRIGGER IF EXISTS case_fact_scans_completed_immutable ON case_fact_scans")
    op.execute("DROP FUNCTION IF EXISTS validate_case_fact_scan_completion()")
    op.execute("DROP TRIGGER IF EXISTS conversation_summaries_validate_insert ON conversation_summaries")
    op.execute("DROP FUNCTION IF EXISTS validate_conversation_summary_insert()")
    for table_name in (
        "agent_plan_versions",
        "agent_budget_events",
        "agent_context_manifests",
        "agent_context_manifest_entries",
        "agent_model_invocations",
        "agent_tool_invocations",
        "conversation_summaries",
        "case_fact_scan_sources",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {table_name}_append_only ON {table_name}")
    op.execute("DROP FUNCTION IF EXISTS reject_agent_harness_mutation()")
    op.drop_constraint("fk_agent_runs_budget_account", "agent_runs", type_="foreignkey")
    op.drop_constraint("fk_agent_runs_validated_plan", "agent_runs", type_="foreignkey")
    op.drop_table("case_fact_current_manifests")
    op.drop_index("ix_case_fact_scan_sources_tenant_scan", table_name="case_fact_scan_sources")
    op.drop_table("case_fact_scan_sources")
    op.drop_index("ix_case_fact_scans_tenant_case", table_name="case_fact_scans")
    op.drop_index("uq_open_full_case_fact_scan", table_name="case_fact_scans")
    op.drop_table("case_fact_scans")
    op.drop_index("ix_conversation_summaries_tenant_conversation", table_name="conversation_summaries")
    op.drop_index("uq_active_conversation_summary_range", table_name="conversation_summaries")
    op.drop_table("conversation_summaries")
    for table_name in ("agent_tool_invocations", "agent_model_invocations"):
        op.drop_index(f"ix_{table_name}_tenant_run_call", table_name=table_name)
        op.drop_table(table_name)
    op.drop_index("ix_agent_context_entries_tenant_manifest", table_name="agent_context_manifest_entries")
    op.drop_table("agent_context_manifest_entries")
    op.drop_table("agent_context_manifests")
    op.drop_index("ix_agent_budget_events_tenant_account", table_name="agent_budget_events")
    op.drop_table("agent_budget_events")
    op.drop_index("ix_agent_budget_accounts_tenant_run", table_name="agent_budget_accounts")
    op.drop_table("agent_budget_accounts")
    op.drop_index("ix_agent_plans_tenant_run", table_name="agent_plan_versions")
    op.drop_table("agent_plan_versions")
    op.drop_constraint("ck_agent_runs_terminal_result_ref", "agent_runs", type_="check")
    for column_name in (
        "terminal_result_version",
        "terminal_result_id",
        "terminal_result_type",
        "budget_account_id",
        "runtime_configuration_bundle_hash",
        "validated_plan_id",
    ):
        op.drop_column("agent_runs", column_name)
    op.drop_constraint("uq_conversations_tenant_conversation", "conversations", type_="unique")
