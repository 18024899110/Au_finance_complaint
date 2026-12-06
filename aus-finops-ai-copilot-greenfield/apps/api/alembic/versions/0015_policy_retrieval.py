"""Add policy, official-source, retrieval, and Collection governance truth.

Revision ID: 0015_policy_retrieval
Revises: 0014_evidence_attest
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0015_policy_retrieval"
down_revision = "0014_evidence_attest"
branch_labels = None
depends_on = None

UUID = sa.Uuid()
NOW = sa.text("CURRENT_TIMESTAMP")


def _id(name: str) -> sa.Column[Any]:
    return sa.Column(name, UUID, primary_key=True)


def _timestamps() -> tuple[sa.Column[Any], sa.Column[Any]]:
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )


def _append_only(table_name: str) -> None:
    op.execute(
        f"CREATE TRIGGER {table_name}_append_only BEFORE UPDATE OR DELETE ON {table_name} "
        "FOR EACH ROW EXECUTE FUNCTION reject_policy_retrieval_mutation()"
    )


def upgrade() -> None:
    op.create_table(
        "tenant_policies",
        _id("policy_id"),
        sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("product_area", sa.String(128), nullable=False),
        sa.Column("jurisdiction", sa.String(64), nullable=False),
        sa.Column("lifecycle_status", sa.String(32), nullable=False),
        sa.Column("current_policy_version_id", UUID),
        sa.Column("pending_policy_version_id", UUID),
        sa.Column("created_by", UUID, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("version > 0", name="ck_tenant_policies_version"),
        sa.UniqueConstraint("tenant_id", "policy_id", name="uq_tenant_policies_tenant_policy"),
    )
    op.create_table(
        "tenant_policy_versions",
        _id("policy_version_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("policy_id", UUID, nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date()),
        sa.Column("approval_status", sa.String(32), nullable=False),
        sa.Column("activation_status", sa.String(32), nullable=False),
        sa.Column("approval_request_id", UUID),
        sa.Column("source_manifest_ref", sa.String(512)),
        sa.Column("processing_config_version", sa.String(128)),
        sa.Column("chunk_config_version", sa.String(128)),
        sa.Column("supersedes_policy_version_id", UUID),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.ForeignKeyConstraint(
            ["tenant_id", "policy_id"],
            ["tenant_policies.tenant_id", "tenant_policies.policy_id"],
            name="fk_policy_versions_tenant_policy",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "source_version_id"],
            ["evidence_source_versions.tenant_id", "evidence_source_versions.source_id", "evidence_source_versions.source_version_id"],
            name="fk_policy_versions_source_version",
        ),
        sa.UniqueConstraint("tenant_id", "policy_id", "version_number", name="uq_policy_version_number"),
        sa.CheckConstraint("version_number > 0", name="ck_policy_versions_version"),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from", name="ck_policy_versions_dates"
        ),
    )
    op.create_index("ix_policy_versions_applicability", "tenant_policy_versions", ["tenant_id", "policy_id", "effective_from", "effective_to"])
    op.create_table(
        "official_source_allowlists",
        _id("source_id"),
        sa.Column("authority", sa.String(256), nullable=False),
        sa.Column("jurisdiction", sa.String(64), nullable=False),
        sa.Column("lifecycle_status", sa.String(32), nullable=False),
        sa.Column("current_allowlist_version_id", UUID),
        sa.Column("pending_allowlist_version_id", UUID),
        sa.Column("current_snapshot_id", UUID),
        sa.Column("pending_snapshot_id", UUID),
        sa.Column("version", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("version > 0", name="ck_official_sources_version"),
    )
    op.create_table(
        "official_source_allowlist_versions",
        _id("allowlist_version_id"),
        sa.Column("source_id", UUID, sa.ForeignKey("official_source_allowlists.source_id"), nullable=False),
        sa.Column("https_origin", sa.String(512), nullable=False),
        sa.Column("allowed_path_prefixes", sa.JSON(), nullable=False),
        sa.Column("redirect_policy", sa.String(32), nullable=False),
        sa.Column("expected_content_types", sa.JSON(), nullable=False),
        sa.Column("sync_schedule_ref", sa.String(256), nullable=False),
        sa.Column("proposal_request_id", UUID, nullable=False),
        sa.Column("approval_request_id", UUID),
        sa.Column("previous_allowlist_version_id", UUID),
        sa.Column("configuration_hash", sa.String(64), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("https_origin ~ '^https://[^/]+$'", name="ck_allowlist_https_origin"),
        sa.UniqueConstraint("source_id", "version_number", name="uq_allowlist_version_number"),
    )
    op.create_table(
        "official_source_sync_jobs",
        _id("sync_job_id"),
        sa.Column("source_id", UUID, sa.ForeignKey("official_source_allowlists.source_id"), nullable=False),
        sa.Column("source_config_version", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("lease_owner", sa.String(128)),
        sa.Column("lease_token", UUID),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("error_code", sa.String(64)),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        *_timestamps(),
        sa.CheckConstraint("attempts >= 0 AND version > 0", name="ck_official_sync_job_counters"),
    )
    op.create_table(
        "official_source_sync_attempts",
        _id("sync_attempt_id"),
        sa.Column("sync_job_id", UUID, sa.ForeignKey("official_source_sync_jobs.sync_job_id"), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(128), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.Column("metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("sync_job_id", "attempt_number", name="uq_official_sync_attempt_number"),
    )
    op.create_table(
        "official_sync_receipts",
        _id("receipt_id"),
        sa.Column("source_id", UUID, sa.ForeignKey("official_source_allowlists.source_id"), nullable=False),
        sa.Column("source_config_version", sa.String(128), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("final_canonical_url", sa.String(2048), nullable=False),
        sa.Column("response_metadata", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("result_kind", sa.String(32), nullable=False),
        sa.Column("safety_manifest_ref", sa.String(512), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("source_id", "source_config_version", "content_hash", name="uq_sync_receipt_hash"),
    )
    op.create_table(
        "official_snapshots",
        _id("snapshot_id"),
        sa.Column("source_id", UUID, sa.ForeignKey("official_source_allowlists.source_id"), nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("authority", sa.String(256), nullable=False),
        sa.Column("jurisdiction", sa.String(64), nullable=False),
        sa.Column("snapshot_version", sa.Integer(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date()),
        sa.Column("sanitized_object_ref", sa.String(512), nullable=False),
        sa.Column("diff_id", UUID),
        sa.Column("approval_status", sa.String(32), nullable=False),
        sa.Column("activation_status", sa.String(32), nullable=False),
        sa.Column("approval_request_id", UUID),
        sa.Column("supersedes_snapshot_id", UUID),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("source_id", "snapshot_version", name="uq_official_snapshot_version"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="ck_snapshot_dates"),
    )
    op.create_table(
        "official_snapshot_diffs",
        _id("diff_id"),
        sa.Column("source_id", UUID, sa.ForeignKey("official_source_allowlists.source_id"), nullable=False),
        sa.Column("old_snapshot_id", UUID),
        sa.Column("new_snapshot_id", UUID, nullable=False),
        sa.Column("structural_change_summary", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("safety_findings", sa.JSON(), nullable=False),
        sa.Column("review_classification", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("new_snapshot_id", name="uq_snapshot_diff_new_snapshot"),
    )
    op.create_table(
        "retrieval_bundles",
        _id("bundle_id"),
        sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("turn_id", UUID, nullable=False),
        sa.Column("purpose", sa.String(64), nullable=False),
        sa.Column("input_fingerprint", sa.String(128), nullable=False),
        sa.Column("fingerprint_key_version", sa.String(128), nullable=False),
        sa.Column("request_signature", sa.String(128), nullable=False),
        sa.Column("authorization_policy_version", sa.String(128), nullable=False),
        sa.Column("logical_collections", sa.JSON(), nullable=False),
        sa.Column("physical_collections", sa.JSON(), nullable=False),
        sa.Column("health_snapshot", sa.JSON(), nullable=False),
        sa.Column("embedding_config_version", sa.String(128), nullable=False),
        sa.Column("retrieval_config_version", sa.String(128), nullable=False),
        sa.Column("integrity_hash", sa.String(64)),
        sa.Column("finalized", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("finalized_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["tenant_id", "case_id"], ["cases.tenant_id", "cases.case_id"], name="fk_bundle_case"),
        sa.ForeignKeyConstraint(["tenant_id", "run_id"], ["agent_runs.tenant_id", "agent_runs.run_id"], name="fk_bundle_run"),
    )
    op.create_index("ix_retrieval_bundles_scope", "retrieval_bundles", ["tenant_id", "case_id", "run_id"])
    op.create_table(
        "retrieval_attempts",
        _id("attempt_id"),
        sa.Column("bundle_id", UUID, sa.ForeignKey("retrieval_bundles.bundle_id"), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("parent_attempt_id", UUID),
        sa.Column("query_fingerprint", sa.String(128), nullable=False),
        sa.Column("fingerprint_key_version", sa.String(128), nullable=False),
        sa.Column("canonicalization_version", sa.String(128), nullable=False),
        sa.Column("rewrite_reason_code", sa.String(64)),
        sa.Column("route_provenance", sa.JSON(), nullable=False),
        sa.Column("timing_metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("bundle_id", "attempt_number", name="uq_retrieval_bundle_attempt"),
        sa.CheckConstraint("attempt_number IN (1, 2)", name="ck_retrieval_attempt_limit"),
    )
    op.create_table(
        "retrieval_candidates",
        _id("candidate_id"),
        sa.Column("attempt_id", UUID, sa.ForeignKey("retrieval_attempts.attempt_id"), nullable=False),
        sa.Column("entity_id", sa.String(128), nullable=False),
        sa.Column("chunk_id", UUID, nullable=False),
        sa.Column("parent_chunk_id", UUID, nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("domain", sa.String(32), nullable=False),
        sa.Column("fused_rank", sa.Integer(), nullable=False),
        sa.Column("score_observations", sa.JSON(), nullable=False),
        sa.Column("physical_collection", sa.String(256), nullable=False),
        sa.Column("embedding_config_version", sa.String(128), nullable=False),
        sa.Column("retrieval_config_version", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("attempt_id", "entity_id", name="uq_retrieval_candidate_entity"),
    )
    op.create_table(
        "retrieval_candidate_validations",
        _id("validation_id"),
        sa.Column("candidate_id", UUID, sa.ForeignKey("retrieval_candidates.candidate_id"), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=False),
        sa.Column("drop_reason", sa.String(64)),
        sa.Column("authoritative_source_version_id", UUID),
        sa.Column("authoritative_content_hash", sa.String(64)),
        sa.Column("validation_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("candidate_id", name="uq_candidate_validation"),
        sa.CheckConstraint("(accepted AND drop_reason IS NULL) OR (NOT accepted AND drop_reason IS NOT NULL)", name="ck_candidate_validation_result"),
    )
    op.create_table(
        "retrieval_selections",
        _id("selection_id"),
        sa.Column("bundle_id", UUID, sa.ForeignKey("retrieval_bundles.bundle_id"), nullable=False),
        sa.Column("candidate_id", UUID, sa.ForeignKey("retrieval_candidates.candidate_id"), nullable=False),
        sa.Column("child_chunk_id", UUID, nullable=False),
        sa.Column("parent_chunk_id", UUID, nullable=False),
        sa.Column("neighbor_chunk_ids", sa.JSON(), nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("rerank_observation", sa.JSON(), nullable=False),
        sa.Column("coverage_role", sa.String(64), nullable=False),
        sa.Column("selection_order", sa.Integer(), nullable=False),
        sa.Column("token_estimate", sa.Integer(), nullable=False),
        sa.Column("citation_ref", sa.String(256), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("bundle_id", "selection_order", name="uq_retrieval_selection_order"),
        sa.CheckConstraint("selection_order > 0 AND token_estimate >= 0", name="ck_retrieval_selection_bounds"),
    )
    op.create_table(
        "search_collection_versions",
        _id("collection_version_id"),
        sa.Column("family", sa.String(64), nullable=False),
        sa.Column("physical_collection", sa.String(256), nullable=False),
        sa.Column("schema_version", sa.String(128), nullable=False),
        sa.Column("embedding_config_version", sa.String(128), nullable=False),
        sa.Column("retrieval_config_version", sa.String(128), nullable=False),
        sa.Column("source_manifest_ref", sa.String(512)),
        sa.Column("build_status", sa.String(32), nullable=False),
        sa.Column("reconciliation_status", sa.String(32), nullable=False),
        sa.Column("gold_set_report_ref", sa.String(512)),
        sa.Column("security_report_ref", sa.String(512)),
        sa.Column("capacity_report_ref", sa.String(512)),
        sa.Column("health_status", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("physical_collection", name="uq_physical_collection"),
        sa.CheckConstraint("version > 0", name="ck_collection_version_positive"),
    )
    op.create_table(
        "search_alias_activations",
        _id("activation_id"),
        sa.Column("family", sa.String(64), nullable=False),
        sa.Column("candidate_collection_version_id", UUID, sa.ForeignKey("search_collection_versions.collection_version_id"), nullable=False),
        sa.Column("expected_current_collection_version_id", UUID),
        sa.Column("first_approver_user_id", UUID, nullable=False),
        sa.Column("second_approver_user_id", UUID),
        sa.Column("first_approval_ref", UUID, nullable=False),
        sa.Column("second_approval_ref", UUID),
        sa.Column("hard_gate_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("executed_by", sa.String(128)),
        sa.Column("execution_receipt", sa.JSON()),
        sa.Column("version", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("second_approver_user_id IS NULL OR second_approver_user_id <> first_approver_user_id", name="ck_alias_distinct_approvers"),
        sa.CheckConstraint("version > 0", name="ck_alias_activation_version"),
    )
    op.create_index("uq_pending_alias_activation", "search_alias_activations", ["family", "candidate_collection_version_id"], unique=True, postgresql_where=sa.text("status IN ('pending_second_approval', 'approved')"))
    op.create_table(
        "search_collection_health_events",
        _id("health_event_id"),
        sa.Column("family", sa.String(64), nullable=False),
        sa.Column("collection_version_id", UUID, sa.ForeignKey("search_collection_versions.collection_version_id"), nullable=False),
        sa.Column("health_status", sa.String(32), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("observation_source", sa.String(128), nullable=False),
        sa.Column("observation", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "CREATE OR REPLACE FUNCTION reject_policy_retrieval_mutation() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql"
        )
        for table_name in (
            "tenant_policy_versions",
            "official_source_allowlist_versions",
            "official_source_sync_attempts",
            "official_sync_receipts",
            "official_snapshots",
            "official_snapshot_diffs",
            "retrieval_attempts",
            "retrieval_candidates",
            "retrieval_candidate_validations",
            "retrieval_selections",
            "search_collection_health_events",
        ):
            _append_only(table_name)


def downgrade() -> None:
    tables = (
        "search_collection_health_events", "search_alias_activations", "search_collection_versions",
        "retrieval_selections", "retrieval_candidate_validations", "retrieval_candidates",
        "retrieval_attempts", "retrieval_bundles", "official_snapshot_diffs", "official_snapshots",
        "official_sync_receipts", "official_source_sync_attempts", "official_source_sync_jobs",
        "official_source_allowlist_versions", "official_source_allowlists", "tenant_policy_versions",
        "tenant_policies",
    )
    bind = op.get_bind()
    if any(bind.exec_driver_sql(f"SELECT EXISTS (SELECT 1 FROM {table_name})").scalar() for table_name in tables):
        raise RuntimeError("Refusing downgrade: policy or retrieval governance records exist")
    if bind.dialect.name == "postgresql":
        for table_name in tables:
            op.execute(f"DROP TRIGGER IF EXISTS {table_name}_append_only ON {table_name}")
        op.execute("DROP FUNCTION IF EXISTS reject_policy_retrieval_mutation()")
    op.drop_index("uq_pending_alias_activation", table_name="search_alias_activations")
    for table_name in tables:
        op.drop_table(table_name)
