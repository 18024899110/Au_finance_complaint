"""Complete append-only operational records for historical experience.

This is a forward-only expansion of revision 0040. It never imports or promotes legacy
`historical_case` records and it never stores raw Case text, customer identifiers, or pseudonym
values outside the encrypted ephemeral schema.
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0041_experience_history"
down_revision = "0040_historical_experience"
branch_labels = None
depends_on = None

UUID = sa.Uuid()
NOW = sa.text("CURRENT_TIMESTAMP")


def _id(name: str) -> sa.Column[Any]:
    return sa.Column(name, UUID, primary_key=True, nullable=False)


def _created() -> sa.Column[Any]:
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW)


def _append_only(table_name: str) -> None:
    op.execute(
        f"CREATE TRIGGER {table_name}_append_only BEFORE UPDATE OR DELETE ON {table_name} "
        "FOR EACH ROW EXECUTE FUNCTION reject_experience_immutable_mutation()"
    )


def upgrade() -> None:
    op.create_table(
        "experience_source_snapshot_items",
        _id("snapshot_item_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("snapshot_id", UUID, nullable=False),
        sa.Column("item_kind", sa.String(32), nullable=False),
        sa.Column("referenced_object_id", UUID, nullable=False),
        sa.Column("referenced_version", sa.Integer, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(["snapshot_id"], ["experience_source_snapshots.snapshot_id"]),
        sa.UniqueConstraint(
            "snapshot_id", "item_kind", "referenced_object_id", "referenced_version",
            name="uq_experience_snapshot_item",
        ),
    )
    op.create_table(
        "experience_candidate_attempts",
        _id("attempt_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("job_id", UUID, nullable=False),
        sa.Column("attempt_no", sa.Integer, nullable=False),
        sa.Column("worker_id", sa.String(128), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("error_code", sa.String(64)),
        _created(),
        sa.ForeignKeyConstraint(["job_id"], ["experience_candidate_jobs.job_id"]),
        sa.UniqueConstraint("job_id", "attempt_no", name="uq_experience_candidate_attempt"),
    )
    op.create_table(
        "experience_transform_summaries",
        _id("transform_summary_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("version_id", UUID, nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("count", sa.Integer, nullable=False),
        sa.Column("policy_hash", sa.String(64), nullable=False),
        sa.Column("rationale_code", sa.String(128), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(["version_id"], ["experience_versions.version_id"]),
    )
    op.create_table(
        "experience_exclusions",
        _id("exclusion_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("experience_id", UUID),
        sa.Column("source_case_relation_ref", sa.String(128), nullable=False),
        sa.Column("source_case_version", sa.Integer, nullable=False),
        sa.Column("reason_code", sa.String(128), nullable=False),
        sa.Column("risk_level", sa.String(16)),
        sa.Column("policy_ref", sa.String(128)),
        _created(),
    )
    op.create_table(
        "experience_rescan_jobs",
        _id("rescan_job_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("version_id", UUID, nullable=False),
        sa.Column("trigger_type", sa.String(32), nullable=False),
        sa.Column("policy_version_id", UUID, nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("lease_owner", sa.String(128)),
        sa.Column("lease_token", UUID),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64)),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        _created(),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.ForeignKeyConstraint(["version_id"], ["experience_versions.version_id"]),
        sa.UniqueConstraint("version_id", "trigger_type", "policy_version_id", name="uq_experience_rescan"),
    )
    op.create_index("ix_experience_rescan_dispatch", "experience_rescan_jobs", ["tenant_id", "status", "available_at"])
    op.create_table(
        "experience_rescan_assessments",
        _id("rescan_assessment_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("rescan_job_id", UUID, nullable=False),
        sa.Column("prior_policy_hash", sa.String(64), nullable=False),
        sa.Column("new_policy_hash", sa.String(64), nullable=False),
        sa.Column("risk_level", sa.String(16), nullable=False),
        sa.Column("publishable", sa.Boolean, nullable=False),
        sa.Column("reason_codes", sa.JSON, nullable=False),
        _created(),
        sa.ForeignKeyConstraint(["rescan_job_id"], ["experience_rescan_jobs.rescan_job_id"]),
    )
    op.create_table(
        "tenant_experience_feature_configs",
        _id("feature_config_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("config_version_id", UUID, nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("kill_switch_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("privacy_detector_policy_id", UUID),
        sa.Column("generalization_policy_id", UUID),
        sa.Column("reidentification_policy_id", UUID),
        sa.Column("generation_config_id", UUID),
        sa.Column("cooling_off_policy_id", UUID),
        sa.Column("rescan_policy_id", UUID),
        sa.Column("retention_policy_id", UUID),
        sa.Column("retrieval_policy_id", UUID),
        sa.Column("quota_policy_id", UUID),
        sa.Column("four_eyes_approval_id", UUID),
        sa.Column("status", sa.String(32), nullable=False, server_default="created"),
        _created(),
        sa.UniqueConstraint("tenant_id", "config_version_id", name="uq_tenant_experience_feature_config"),
    )
    op.create_table(
        "experience_pseudonym_cleanup_receipts",
        _id("cleanup_receipt_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("map_id", UUID, nullable=False),
        sa.Column("job_id", UUID, nullable=False),
        sa.Column("operation_id", UUID, nullable=False),
        sa.Column("deletion_reason", sa.String(64), nullable=False),
        sa.Column("ciphertext_deleted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("wrapped_key_destroyed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("proof_hash", sa.String(64), nullable=False),
        _created(),
        sa.UniqueConstraint("map_id", name="uq_experience_cleanup_map"),
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table in (
            "experience_source_snapshot_items",
            "experience_candidate_attempts",
            "experience_transform_summaries",
            "experience_exclusions",
            "experience_rescan_assessments",
            "experience_pseudonym_cleanup_receipts",
        ):
            _append_only(table)
        op.execute("REVOKE ALL ON SCHEMA privacy_ephemeral FROM PUBLIC")
        op.execute("REVOKE ALL ON privacy_ephemeral.experience_pseudonym_maps FROM PUBLIC")


def downgrade() -> None:
    raise RuntimeError("Plan 07 experience history is forward-only; use a reviewed forward fix")
