"""Add the tenant-isolated historical experience foundation.

The revision is intentionally forward-only: experience rows are immutable audit/history and must
be retired through lifecycle commands rather than destructive schema rollback.
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0040_historical_experience"
down_revision = "0039_user_display_name"
branch_labels = None
depends_on = None

UUID = sa.Uuid()
NOW = sa.text("CURRENT_TIMESTAMP")


def _id(name: str = "id") -> sa.Column[Any]:
    return sa.Column(name, UUID, primary_key=True, nullable=False)


def _created() -> sa.Column[Any]:
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW)


def upgrade() -> None:
    op.create_table(
        "historical_case_experiences",
        _id("experience_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("source_case_relation_ref", sa.String(128), nullable=False),
        sa.Column("current_version_id", UUID),
        sa.Column("pending_version_id", UUID),
        sa.Column("lifecycle_status", sa.String(40), nullable=False),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        _created(),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("tenant_id", "source_case_relation_ref", name="uq_experience_source_relation"),
    )
    op.create_index(
        "ix_experiences_tenant_status",
        "historical_case_experiences",
        ["tenant_id", "lifecycle_status"],
    )

    op.create_table(
        "experience_source_snapshots",
        _id("snapshot_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("source_case_relation_ref", sa.String(128), nullable=False),
        sa.Column("source_case_version", sa.Integer, nullable=False),
        sa.Column("approved_draft_version_id", UUID, nullable=False),
        sa.Column("draft_content_hash", sa.String(64), nullable=False),
        sa.Column("compliance_evaluation_id", UUID, nullable=False),
        sa.Column("approval_decision_id", UUID, nullable=False),
        sa.Column("minimized_projection", sa.JSON, nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False, unique=True),
        _created(),
        sa.UniqueConstraint(
            "tenant_id", "source_case_relation_ref", "source_case_version", "snapshot_hash",
            name="uq_experience_snapshot_source_version",
        ),
    )

    op.create_table(
        "experience_versions",
        _id("version_id"),
        sa.Column("experience_id", UUID, nullable=False),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("lifecycle_status", sa.String(40), nullable=False),
        sa.Column("source_snapshot_id", UUID),
        sa.Column("structured_content", sa.JSON, nullable=False),
        sa.Column("canonical_search_text", sa.Text, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("source_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("detector_bundle_hash", sa.String(64)),
        sa.Column("generalization_policy_hash", sa.String(64)),
        sa.Column("fidelity_result_hash", sa.String(64)),
        sa.Column("parent_version_id", UUID),
        _created(),
        sa.ForeignKeyConstraint(["experience_id"], ["historical_case_experiences.experience_id"]),
        sa.ForeignKeyConstraint(["source_snapshot_id"], ["experience_source_snapshots.snapshot_id"]),
        sa.UniqueConstraint("experience_id", "version_no", name="uq_experience_version_number"),
        sa.UniqueConstraint("experience_id", "content_hash", name="uq_experience_version_hash"),
    )
    op.create_index("ix_experience_versions_tenant_status", "experience_versions", ["tenant_id", "lifecycle_status"])

    op.create_table(
        "experience_candidate_jobs",
        _id("job_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("source_case_relation_ref", sa.String(128), nullable=False),
        sa.Column("source_case_version", sa.Integer, nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("config_version_id", UUID, nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False, unique=True),
        sa.Column("lease_owner", sa.String(128)),
        sa.Column("lease_token", UUID),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64)),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        _created(),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint(
            "tenant_id", "source_case_relation_ref", "source_case_version", "config_version_id",
            name="uq_experience_candidate_source_config",
        ),
    )
    op.create_index(
        "ix_experience_candidate_jobs_dispatch",
        "experience_candidate_jobs",
        ["tenant_id", "status", "available_at"],
    )

    op.create_table(
        "experience_privacy_assessments",
        _id("assessment_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("version_id", UUID, nullable=False),
        sa.Column("detector_bundle_hash", sa.String(64), nullable=False),
        sa.Column("generalization_policy_hash", sa.String(64), nullable=False),
        sa.Column("residual_scan_hash", sa.String(64), nullable=False),
        sa.Column("fidelity_result_hash", sa.String(64), nullable=False),
        sa.Column("reidentification_policy_hash", sa.String(64), nullable=False),
        sa.Column("risk_level", sa.String(16), nullable=False),
        sa.Column("publishable", sa.Boolean, nullable=False),
        sa.Column("finding_count", sa.Integer, nullable=False, server_default="0"),
        _created(),
        sa.ForeignKeyConstraint(["version_id"], ["experience_versions.version_id"]),
    )
    op.create_table(
        "experience_privacy_findings",
        _id("finding_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("assessment_id", UUID, nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("location_code", sa.String(128), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("hard_block", sa.Boolean, nullable=False),
        sa.Column("value_fingerprint", sa.String(64), nullable=False),
        sa.Column("detector_version", sa.String(128), nullable=False),
        sa.Column("metadata", sa.JSON),
        _created(),
        sa.ForeignKeyConstraint(["assessment_id"], ["experience_privacy_assessments.assessment_id"]),
    )

    op.create_table(
        "experience_approvals",
        _id("approval_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("version_id", UUID, nullable=False),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("actor_id", UUID, nullable=False),
        sa.Column("actor_role", sa.String(64), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        _created(),
        sa.ForeignKeyConstraint(["version_id"], ["experience_versions.version_id"]),
        sa.UniqueConstraint("version_id", "stage", "actor_id", name="uq_experience_approval_actor"),
    )
    op.create_index("ix_experience_approvals_tenant_version", "experience_approvals", ["tenant_id", "version_id"])

    op.create_table(
        "experience_lifecycle_events",
        _id("event_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("experience_id", UUID, nullable=False),
        sa.Column("version_id", UUID),
        sa.Column("from_status", sa.String(40)),
        sa.Column("to_status", sa.String(40), nullable=False),
        sa.Column("reason_code", sa.String(128), nullable=False),
        sa.Column("actor_id", UUID),
        sa.Column("operation_id", UUID, nullable=False),
        sa.Column("metadata", sa.JSON),
        _created(),
    )
    op.create_table(
        "experience_chunks",
        _id("chunk_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("version_id", UUID, nullable=False),
        sa.Column("chunk_kind", sa.String(16), nullable=False),
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.Column("sanitized_text", sa.Text, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("index_visibility", sa.String(16), nullable=False, server_default="staged"),
        _created(),
        sa.ForeignKeyConstraint(["version_id"], ["experience_versions.version_id"]),
    )
    op.create_table(
        "experience_index_items",
        _id("index_item_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("version_id", UUID, nullable=False),
        sa.Column("chunk_id", UUID, nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=False, unique=True),
        sa.Column("collection_family", sa.String(64), nullable=False),
        sa.Column("physical_collection", sa.String(256), nullable=False),
        sa.Column("processing_config_version", sa.String(128), nullable=False),
        sa.Column("search_index_job_id", UUID),
        sa.Column("reconciliation_id", UUID),
        sa.Column("content_hash", sa.String(64), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(["version_id"], ["experience_versions.version_id"]),
        sa.ForeignKeyConstraint(["chunk_id"], ["experience_chunks.chunk_id"]),
    )

    op.create_table(
        "experience_usage",
        _id("usage_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("conversation_id", UUID, nullable=False),
        sa.Column("turn_id", UUID, nullable=False),
        sa.Column("run_id", UUID, nullable=False),
        sa.Column("agent_purpose", sa.String(16), nullable=False),
        sa.Column("retrieval_bundle_id", UUID),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("request_signature", sa.JSON, nullable=False),
        sa.Column("returned_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("adopted_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("degraded", sa.Boolean, nullable=False, server_default=sa.false()),
        _created(),
    )
    op.create_table(
        "experience_usage_items",
        _id("usage_item_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("usage_id", UUID, nullable=False),
        sa.Column("version_id", UUID, nullable=False),
        sa.Column("rank", sa.Integer, nullable=False),
        sa.Column("relevance_band", sa.String(32), nullable=False),
        sa.Column("adopted", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("affected_draft", sa.Boolean, nullable=False, server_default=sa.false()),
        _created(),
        sa.ForeignKeyConstraint(["usage_id"], ["experience_usage.usage_id"]),
        sa.ForeignKeyConstraint(["version_id"], ["experience_versions.version_id"]),
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """CREATE OR REPLACE FUNCTION reject_experience_immutable_mutation() RETURNS trigger AS $$
            BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql"""
        )
        immutable_tables = (
            "experience_source_snapshots",
            "experience_versions",
            "experience_privacy_assessments",
            "experience_privacy_findings",
            "experience_approvals",
            "experience_lifecycle_events",
            "experience_chunks",
            "experience_index_items",
            "experience_usage",
            "experience_usage_items",
        )
        for table in immutable_tables:
            op.execute(
                f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION reject_experience_immutable_mutation()"
            )
        op.execute("CREATE SCHEMA IF NOT EXISTS privacy_ephemeral")
        op.execute(
            """CREATE TABLE privacy_ephemeral.experience_pseudonym_maps (
                map_id uuid PRIMARY KEY,
                tenant_id uuid NOT NULL,
                job_id uuid NOT NULL,
                version_id uuid,
                encrypted_payload bytea NOT NULL,
                wrapped_dek bytea NOT NULL,
                expires_at timestamptz NOT NULL,
                version integer NOT NULL DEFAULT 1,
                created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )


def downgrade() -> None:
    raise RuntimeError("Plan 07 experience history is forward-only; use a reviewed forward fix")
