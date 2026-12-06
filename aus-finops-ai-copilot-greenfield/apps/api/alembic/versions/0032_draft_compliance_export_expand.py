"""Add immutable Draft, Compliance, human review, and export truth.

Revision ID: 0032_draft_compliance_export
Revises: 0031_policy_bundle_issue_scope

This is deliberately forward-only: immutable approval and export history cannot be collapsed
without losing an audit trail.  A deployment rollback must use a forward corrective migration.
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0032_draft_compliance_export"
down_revision = "0031_policy_bundle_issue_scope"
branch_labels = None
depends_on = None

UUID: Any = sa.Uuid()
NOW = sa.text("now()")


def _id(name: str) -> sa.Column[Any]:
    return sa.Column(name, UUID, primary_key=True)


def _created() -> sa.Column[Any]:
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW)


def _append_only(table_name: str) -> None:
    op.execute(
        f"CREATE TRIGGER {table_name}_append_only BEFORE UPDATE OR DELETE ON {table_name} "
        "FOR EACH ROW EXECUTE FUNCTION reject_plan06_immutable_mutation()"
    )


def upgrade() -> None:
    op.create_table(
        "draft_template_versions",
        _id("template_version_id"),
        sa.Column("template_key", sa.String(128), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("section_contract", sa.JSON(), nullable=False),
        sa.Column("rendering_config_ref", sa.String(256), nullable=False),
        sa.Column("rendering_config_hash", sa.String(64), nullable=False),
        sa.Column("lifecycle_status", sa.String(32), nullable=False),
        sa.Column("created_by_id", UUID, nullable=False),
        _created(),
        sa.CheckConstraint("version_no > 0", name="ck_draft_template_version_positive"),
        sa.UniqueConstraint("template_key", "version_no", name="uq_draft_template_version"),
    )
    op.create_table(
        "draft_basis_snapshots",
        _id("snapshot_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("case_version", sa.Integer(), nullable=False),
        sa.Column("evidence_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("fact_evidence_count", sa.Integer(), nullable=False),
        sa.Column("policy_evidence_count", sa.Integer(), nullable=False),
        sa.Column("policy_applicability_signature", sa.String(64), nullable=False),
        sa.Column("configuration_bundle_hash", sa.String(64), nullable=False),
        sa.Column("prompt_bundle_ref", sa.String(256), nullable=False),
        sa.Column("model_policy_ref", sa.String(256), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.case_id"],
            name="fk_draft_basis_case",
        ),
        sa.CheckConstraint("case_version > 0", name="ck_draft_basis_case_version"),
        sa.CheckConstraint(
            "fact_evidence_count >= 0 AND policy_evidence_count >= 0", name="ck_draft_basis_counts"
        ),
        sa.UniqueConstraint("tenant_id", "snapshot_id", name="uq_draft_basis_tenant"),
        sa.UniqueConstraint("tenant_id", "snapshot_hash", name="uq_draft_basis_snapshot_hash"),
    )
    op.create_index("ix_draft_basis_tenant_case", "draft_basis_snapshots", ["tenant_id", "case_id"])
    op.create_table(
        "draft_basis_items",
        _id("basis_item_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("snapshot_id", UUID, nullable=False),
        sa.Column("evidence_id", UUID, nullable=False),
        sa.Column("evidence_version", sa.Integer(), nullable=False),
        sa.Column("evidence_content_hash", sa.String(64), nullable=False),
        sa.Column("citation_role", sa.String(32), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "snapshot_id"],
            ["draft_basis_snapshots.tenant_id", "draft_basis_snapshots.snapshot_id"],
            name="fk_draft_basis_item_snapshot",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "evidence_id"],
            ["evidence_items.tenant_id", "evidence_items.case_id", "evidence_items.evidence_id"],
            name="fk_draft_basis_item_evidence",
        ),
        sa.CheckConstraint("evidence_version > 0", name="ck_draft_basis_item_evidence_version"),
        sa.CheckConstraint("citation_role IN ('fact', 'policy')", name="ck_draft_basis_item_role"),
        sa.UniqueConstraint(
            "tenant_id",
            "snapshot_id",
            "evidence_id",
            "citation_role",
            name="uq_draft_basis_item_evidence_role",
        ),
    )
    op.create_table(
        "draft_versions",
        _id("draft_version_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("conversation_id", UUID, nullable=False),
        sa.Column("turn_id", UUID, nullable=True),
        sa.Column("run_id", UUID, nullable=True),
        sa.Column("parent_version_id", UUID, nullable=True),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("template_version_id", UUID, nullable=False),
        sa.Column("canonical_content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("basis_snapshot_id", UUID, nullable=False),
        sa.Column("basis_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("created_by_type", sa.String(32), nullable=False),
        sa.Column("created_by_id", UUID, nullable=True),
        sa.Column("human_content_author_id", UUID, nullable=True),
        sa.Column("creation_operation_id", UUID, nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.case_id"],
            name="fk_draft_version_case",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "conversation_id"],
            ["conversations.tenant_id", "conversations.conversation_id"],
            name="fk_draft_version_conversation",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_draft_version_run",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "basis_snapshot_id"],
            ["draft_basis_snapshots.tenant_id", "draft_basis_snapshots.snapshot_id"],
            name="fk_draft_version_basis",
        ),
        sa.ForeignKeyConstraint(
            ["template_version_id"],
            ["draft_template_versions.template_version_id"],
            name="fk_draft_version_template",
        ),
        sa.CheckConstraint("version_no > 0", name="ck_draft_version_positive"),
        sa.CheckConstraint(
            "origin IN ('agent_generated', 'human_edited', 'repaired')",
            name="ck_draft_version_origin",
        ),
        sa.UniqueConstraint("tenant_id", "draft_version_id", name="uq_draft_version_tenant"),
        sa.UniqueConstraint(
            "tenant_id", "case_id", "version_no", name="uq_draft_version_case_number"
        ),
        sa.UniqueConstraint(
            "tenant_id", "creation_operation_id", name="uq_draft_version_creation_operation"
        ),
    )
    op.create_index(
        "ix_draft_versions_tenant_case", "draft_versions", ["tenant_id", "case_id", "version_no"]
    )
    op.create_table(
        "draft_sections",
        _id("section_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("draft_version_id", UUID, nullable=False),
        sa.Column("section_key", sa.String(64), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("heading_key", sa.String(64), nullable=False),
        sa.Column("canonical_text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("build_mode", sa.String(32), nullable=False),
        sa.Column("source_parent_section_id", UUID, nullable=True),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_section_version",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_parent_section_id"],
            ["draft_sections.tenant_id", "draft_sections.section_id"],
            name="fk_draft_section_parent",
        ),
        sa.CheckConstraint("ordinal >= 0", name="ck_draft_section_ordinal"),
        sa.CheckConstraint(
            "build_mode IN ('generated', 'copied', 'human_edited')",
            name="ck_draft_section_build_mode",
        ),
        sa.UniqueConstraint("tenant_id", "section_id", name="uq_draft_section_tenant"),
        sa.UniqueConstraint(
            "tenant_id", "draft_version_id", "section_key", name="uq_draft_section_key"
        ),
        sa.UniqueConstraint(
            "tenant_id", "draft_version_id", "ordinal", name="uq_draft_section_ordinal"
        ),
    )
    op.create_table(
        "draft_version_states",
        sa.Column("draft_version_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("lifecycle_status", sa.String(32), nullable=False),
        sa.Column("latest_compliance_evaluation_id", UUID, nullable=True),
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_state_version",
        ),
        sa.CheckConstraint("state_version >= 0", name="ck_draft_state_version"),
        sa.CheckConstraint(
            "lifecycle_status IN ('generated', 'validating', 'requires_human_review', 'passed', 'approval_pending', 'approved', 'blocked', 'superseded')",
            name="ck_draft_state_status",
        ),
    )
    op.create_table(
        "draft_version_events",
        _id("event_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("draft_version_id", UUID, nullable=False),
        sa.Column("from_status", sa.String(32), nullable=True),
        sa.Column("to_status", sa.String(32), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("actor_type", sa.String(32), nullable=False),
        sa.Column("actor_id", UUID, nullable=True),
        sa.Column("operation_id", UUID, nullable=False),
        sa.Column("safe_metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_event_version",
        ),
    )
    op.create_index(
        "ix_draft_events_tenant_version", "draft_version_events", ["tenant_id", "draft_version_id"]
    )

    # These nullable expansion columns preserve pre-Plan-06 rows.  The validation trigger below
    # makes the full composite reference mandatory as soon as a row participates in the new model.
    with op.batch_alter_table("draft_citations") as batch:
        batch.add_column(sa.Column("draft_version_id", UUID, nullable=True))
        batch.add_column(sa.Column("section_id", UUID, nullable=True))
        batch.add_column(sa.Column("claim_start_offset", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("claim_end_offset", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("evidence_version", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("evidence_content_hash", sa.String(64), nullable=True))
        batch.add_column(sa.Column("validation_operation_id", UUID, nullable=True))
        batch.create_foreign_key(
            "fk_draft_citation_version",
            "draft_versions",
            ["tenant_id", "draft_version_id"],
            ["tenant_id", "draft_version_id"],
        )
        batch.create_foreign_key(
            "fk_draft_citation_section",
            "draft_sections",
            ["tenant_id", "section_id"],
            ["tenant_id", "section_id"],
        )
    op.create_index(
        "uq_draft_citation_operation",
        "draft_citations",
        [
            "tenant_id",
            "draft_version_id",
            "section_id",
            "claim_start_offset",
            "claim_end_offset",
            "evidence_id",
            "citation_role",
            "validation_operation_id",
        ],
        unique=True,
        postgresql_where=sa.text("draft_version_id IS NOT NULL"),
    )

    op.create_table(
        "compliance_evaluations",
        _id("evaluation_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("draft_version_id", UUID, nullable=False),
        sa.Column("draft_content_hash", sa.String(64), nullable=False),
        sa.Column("basis_snapshot_id", UUID, nullable=False),
        sa.Column("basis_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("run_id", UUID, nullable=True),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("ruleset_version", sa.String(128), nullable=False),
        sa.Column("model_policy_ref", sa.String(256), nullable=False),
        sa.Column("prompt_bundle_ref", sa.String(256), nullable=False),
        sa.Column("deterministic_result_hash", sa.String(64), nullable=False),
        sa.Column("semantic_result_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("evaluation_hash", sa.String(64), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_compliance_evaluation_draft",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_compliance_evaluation_run",
        ),
        sa.CheckConstraint("attempt_no > 0", name="ck_compliance_evaluation_attempt"),
        sa.CheckConstraint(
            "status IN ('running', 'requires_human_review', 'passed', 'blocked')",
            name="ck_compliance_evaluation_status",
        ),
        sa.UniqueConstraint("tenant_id", "evaluation_id", name="uq_compliance_evaluation_tenant"),
        sa.UniqueConstraint(
            "tenant_id", "draft_version_id", "attempt_no", name="uq_compliance_evaluation_attempt"
        ),
    )
    op.create_table(
        "compliance_findings",
        _id("finding_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("evaluation_id", UUID, nullable=False),
        sa.Column("draft_version_id", UUID, nullable=False),
        sa.Column("section_id", UUID, nullable=True),
        sa.Column("finding_type", sa.String(64), nullable=False),
        sa.Column("severity_floor", sa.String(16), nullable=False),
        sa.Column("final_severity", sa.String(16), nullable=False),
        sa.Column("is_blocking", sa.Boolean(), nullable=False),
        sa.Column("is_reviewable", sa.Boolean(), nullable=False),
        sa.Column("is_hard_block", sa.Boolean(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("required_action", sa.Text(), nullable=False),
        sa.Column("evidence_refs_hash", sa.String(64), nullable=False),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "evaluation_id"],
            ["compliance_evaluations.tenant_id", "compliance_evaluations.evaluation_id"],
            name="fk_compliance_finding_evaluation",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_compliance_finding_draft",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "section_id"],
            ["draft_sections.tenant_id", "draft_sections.section_id"],
            name="fk_compliance_finding_section",
        ),
        sa.CheckConstraint(
            "severity_floor IN ('low', 'medium', 'high', 'critical') AND final_severity IN ('low', 'medium', 'high', 'critical')",
            name="ck_compliance_finding_severity",
        ),
        sa.CheckConstraint(
            "NOT (is_hard_block AND is_reviewable)", name="ck_compliance_finding_hard_reviewable"
        ),
        sa.UniqueConstraint("tenant_id", "finding_id", name="uq_compliance_finding_tenant"),
        sa.UniqueConstraint(
            "tenant_id", "evaluation_id", "fingerprint", name="uq_compliance_finding_fingerprint"
        ),
    )
    op.create_index(
        "ix_compliance_findings_tenant_draft",
        "compliance_findings",
        ["tenant_id", "draft_version_id"],
    )
    op.create_table(
        "compliance_finding_evidence",
        _id("finding_evidence_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("finding_id", UUID, nullable=False),
        sa.Column("evidence_id", UUID, nullable=False),
        sa.Column("evidence_version", sa.Integer(), nullable=False),
        sa.Column("evidence_content_hash", sa.String(64), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "finding_id"],
            ["compliance_findings.tenant_id", "compliance_findings.finding_id"],
            name="fk_compliance_finding_evidence_finding",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "evidence_id"],
            ["evidence_items.tenant_id", "evidence_items.case_id", "evidence_items.evidence_id"],
            name="fk_compliance_finding_evidence_item",
        ),
        sa.UniqueConstraint(
            "tenant_id", "finding_id", "evidence_id", name="uq_compliance_finding_evidence"
        ),
    )
    op.create_table(
        "compliance_finding_dispositions",
        _id("disposition_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("finding_id", UUID, nullable=False),
        sa.Column("draft_version_id", UUID, nullable=False),
        sa.Column("evaluation_id", UUID, nullable=False),
        sa.Column("decision", sa.String(64), nullable=False),
        sa.Column("actor_id", UUID, nullable=False),
        sa.Column("signed_reason_ciphertext", sa.Text(), nullable=False),
        sa.Column("supporting_material_ref", sa.String(512), nullable=True),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "finding_id"],
            ["compliance_findings.tenant_id", "compliance_findings.finding_id"],
            name="fk_compliance_disposition_finding",
        ),
    )

    op.create_table(
        "draft_review_tasks",
        _id("task_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("draft_version_id", UUID, nullable=False),
        sa.Column("task_type", sa.String(32), nullable=False),
        sa.Column("domain_target_type", sa.String(64), nullable=False),
        sa.Column("domain_target_id", UUID, nullable=False),
        sa.Column("assigned_to", UUID, nullable=True),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_review_task_draft",
        ),
        sa.UniqueConstraint("tenant_id", "task_id", name="uq_draft_review_task_tenant"),
    )
    op.create_index(
        "ix_draft_review_tasks_tenant_assignee", "draft_review_tasks", ["tenant_id", "assigned_to"]
    )
    op.create_index(
        "uq_open_draft_review_task",
        "draft_review_tasks",
        ["tenant_id", "domain_target_type", "domain_target_id", "task_type"],
        unique=True,
        postgresql_where=sa.text("true"),
    )
    op.create_table(
        "draft_review_task_states",
        sa.Column("task_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["draft_review_tasks.tenant_id", "draft_review_tasks.task_id"],
            name="fk_draft_review_task_state_task",
        ),
        sa.CheckConstraint("state_version >= 0", name="ck_draft_review_task_state_version"),
    )
    op.create_table(
        "draft_review_task_events",
        _id("event_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("task_id", UUID, nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("from_status", sa.String(32), nullable=True),
        sa.Column("to_status", sa.String(32), nullable=False),
        sa.Column("actor_id", UUID, nullable=True),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("operation_id", UUID, nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["draft_review_tasks.tenant_id", "draft_review_tasks.task_id"],
            name="fk_draft_review_task_event_task",
        ),
    )
    op.create_index(
        "ix_draft_review_task_events_tenant_task",
        "draft_review_task_events",
        ["tenant_id", "task_id"],
    )
    op.create_table(
        "draft_approval_submissions",
        _id("submission_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("draft_version_id", UUID, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("compliance_evaluation_id", UUID, nullable=False),
        sa.Column("basis_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("submitted_by_id", UUID, nullable=False),
        sa.Column("signed_reason_ciphertext", sa.Text(), nullable=False),
        sa.Column("operation_id", UUID, nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_submission_draft",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "compliance_evaluation_id"],
            ["compliance_evaluations.tenant_id", "compliance_evaluations.evaluation_id"],
            name="fk_draft_submission_evaluation",
        ),
        sa.UniqueConstraint("tenant_id", "submission_id", name="uq_draft_submission_tenant"),
    )
    op.create_index(
        "uq_pending_draft_submission",
        "draft_approval_submissions",
        ["tenant_id", "draft_version_id", "content_hash", "compliance_evaluation_id"],
        unique=True,
    )
    op.create_table(
        "draft_approval_decisions",
        _id("decision_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("submission_id", UUID, nullable=False),
        sa.Column("draft_version_id", UUID, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("compliance_evaluation_id", UUID, nullable=False),
        sa.Column("basis_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("actor_id", UUID, nullable=False),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("signed_reason_ciphertext", sa.Text(), nullable=False),
        sa.Column("operation_id", UUID, nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "submission_id"],
            ["draft_approval_submissions.tenant_id", "draft_approval_submissions.submission_id"],
            name="fk_draft_decision_submission",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_draft_decision_draft",
        ),
        sa.CheckConstraint(
            "decision IN ('approve', 'reject', 'request_revision')", name="ck_draft_decision_value"
        ),
        sa.UniqueConstraint("tenant_id", "submission_id", name="uq_draft_decision_submission"),
        sa.UniqueConstraint("tenant_id", "decision_id", name="uq_draft_decision_tenant"),
    )
    op.create_table(
        "draft_approval_invalidations",
        _id("invalidation_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("decision_id", UUID, nullable=False),
        sa.Column("dependency_type", sa.String(64), nullable=False),
        sa.Column("dependency_id", UUID, nullable=False),
        sa.Column("dependency_version", sa.Integer(), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("source_operation_id", UUID, nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "decision_id"],
            ["draft_approval_decisions.tenant_id", "draft_approval_decisions.decision_id"],
            name="fk_draft_invalidation_decision",
        ),
        sa.CheckConstraint(
            "dependency_version > 0", name="ck_draft_invalidation_dependency_version"
        ),
    )

    op.create_table(
        "export_jobs",
        _id("export_job_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("draft_version_id", UUID, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("approval_decision_id", UUID, nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("idempotency_key", sa.String(255), nullable=False),
        sa.Column("lease_owner", sa.String(128), nullable=True),
        sa.Column("lease_token", UUID, nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_no", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        _created(),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.ForeignKeyConstraint(
            ["tenant_id", "draft_version_id"],
            ["draft_versions.tenant_id", "draft_versions.draft_version_id"],
            name="fk_export_job_draft",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "approval_decision_id"],
            ["draft_approval_decisions.tenant_id", "draft_approval_decisions.decision_id"],
            name="fk_export_job_approval",
        ),
        sa.CheckConstraint("format IN ('docx', 'pdf')", name="ck_export_job_format"),
        sa.CheckConstraint("attempt_no >= 0 AND version >= 0", name="ck_export_job_versions"),
        sa.CheckConstraint(
            "(lease_owner IS NULL AND lease_token IS NULL AND lease_expires_at IS NULL) OR (lease_owner IS NOT NULL AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL)",
            name="ck_export_job_lease_pair",
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_export_job_idempotency"),
        sa.UniqueConstraint("tenant_id", "export_job_id", name="uq_export_job_tenant"),
    )
    op.create_index(
        "ix_export_jobs_watchdog", "export_jobs", ["status", "lease_expires_at", "available_at"]
    )
    op.create_table(
        "export_attempts",
        _id("export_attempt_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("export_job_id", UUID, nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(128), nullable=False),
        sa.Column("renderer_version", sa.String(128), nullable=False),
        sa.Column("renderer_config_hash", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "export_job_id"],
            ["export_jobs.tenant_id", "export_jobs.export_job_id"],
            name="fk_export_attempt_job",
        ),
        sa.UniqueConstraint(
            "tenant_id", "export_job_id", "attempt_no", name="uq_export_attempt_number"
        ),
    )
    op.create_table(
        "export_artifacts",
        _id("artifact_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("export_job_id", UUID, nullable=False),
        sa.Column("draft_version_id", UUID, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("approval_decision_id", UUID, nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("object_ref", sa.String(512), nullable=False),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("renderer_version", sa.String(128), nullable=False),
        sa.Column("template_version", sa.String(128), nullable=False),
        sa.Column("font_config_version", sa.String(128), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "export_job_id"],
            ["export_jobs.tenant_id", "export_jobs.export_job_id"],
            name="fk_export_artifact_job",
        ),
        sa.CheckConstraint("size_bytes >= 0", name="ck_export_artifact_size"),
        sa.UniqueConstraint("tenant_id", "artifact_id", name="uq_export_artifact_tenant"),
        sa.UniqueConstraint(
            "tenant_id",
            "draft_version_id",
            "content_hash",
            "approval_decision_id",
            "format",
            name="uq_export_artifact_success",
        ),
    )
    op.create_table(
        "export_download_grants",
        _id("grant_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("artifact_id", UUID, nullable=False),
        sa.Column("actor_id", UUID, nullable=False),
        sa.Column("approval_decision_id", UUID, nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        _created(),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.ForeignKeyConstraint(
            ["tenant_id", "artifact_id"],
            ["export_artifacts.tenant_id", "export_artifacts.artifact_id"],
            name="fk_export_grant_artifact",
        ),
        sa.CheckConstraint("version >= 0", name="ck_export_grant_version"),
        sa.UniqueConstraint("token_hash", name="uq_export_grant_token_hash"),
    )
    op.create_table(
        "export_download_receipts",
        _id("receipt_id"),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("artifact_id", UUID, nullable=False),
        sa.Column("actor_id", UUID, nullable=False),
        sa.Column("authorization_proof_hash", sa.String(64), nullable=False),
        sa.Column("result", sa.String(32), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(
            ["tenant_id", "artifact_id"],
            ["export_artifacts.tenant_id", "export_artifacts.artifact_id"],
            name="fk_export_receipt_artifact",
        ),
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """CREATE OR REPLACE FUNCTION reject_plan06_immutable_mutation() RETURNS trigger AS $$ BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql"""
        )
        for table_name in (
            "draft_template_versions",
            "draft_basis_snapshots",
            "draft_basis_items",
            "draft_versions",
            "draft_sections",
            "draft_version_events",
            "draft_citations",
            "compliance_evaluations",
            "compliance_findings",
            "compliance_finding_evidence",
            "compliance_finding_dispositions",
            "draft_review_tasks",
            "draft_review_task_events",
            "draft_approval_submissions",
            "draft_approval_decisions",
            "draft_approval_invalidations",
            "export_attempts",
            "export_artifacts",
            "export_download_receipts",
        ):
            _append_only(table_name)
        op.execute("""
        CREATE OR REPLACE FUNCTION validate_plan06_insert() RETURNS trigger AS $$
        DECLARE parent_case uuid; parent_version integer; submitter uuid; author_id uuid;
        BEGIN
          IF TG_TABLE_NAME = 'draft_versions' AND NEW.parent_version_id IS NOT NULL THEN
            SELECT case_id, version_no INTO parent_case, parent_version FROM draft_versions WHERE tenant_id = NEW.tenant_id AND draft_version_id = NEW.parent_version_id;
            IF parent_case IS NULL OR parent_case <> NEW.case_id OR parent_version >= NEW.version_no THEN RAISE EXCEPTION 'Draft parent must be earlier in the same tenant and Case'; END IF;
          ELSIF TG_TABLE_NAME = 'draft_sections' AND NEW.source_parent_section_id IS NOT NULL THEN
            IF NOT EXISTS (SELECT 1 FROM draft_sections parent JOIN draft_versions parent_draft ON parent_draft.tenant_id = parent.tenant_id AND parent_draft.draft_version_id = parent.draft_version_id JOIN draft_versions child_draft ON child_draft.tenant_id = NEW.tenant_id AND child_draft.draft_version_id = NEW.draft_version_id WHERE parent.tenant_id = NEW.tenant_id AND parent.section_id = NEW.source_parent_section_id AND parent_draft.case_id = child_draft.case_id AND parent_draft.version_no < child_draft.version_no) THEN RAISE EXCEPTION 'Copied section parent must be an earlier Draft section in the same Case'; END IF;
          ELSIF TG_TABLE_NAME = 'draft_citations' AND NEW.draft_version_id IS NOT NULL THEN
            IF NEW.section_id IS NULL OR NEW.claim_start_offset IS NULL OR NEW.claim_end_offset IS NULL OR NEW.evidence_version IS NULL OR NEW.evidence_content_hash IS NULL OR NEW.validation_operation_id IS NULL OR NEW.claim_start_offset < 0 OR NEW.claim_end_offset <= NEW.claim_start_offset THEN RAISE EXCEPTION 'New Draft Citation must contain an exact section, span, Evidence version, and operation'; END IF;
            IF NOT EXISTS (SELECT 1 FROM draft_versions WHERE tenant_id = NEW.tenant_id AND case_id = NEW.case_id AND draft_version_id = NEW.draft_version_id) THEN RAISE EXCEPTION 'Citation Draft scope mismatch'; END IF;
            IF NOT EXISTS (SELECT 1 FROM evidence_items WHERE tenant_id = NEW.tenant_id AND case_id = NEW.case_id AND evidence_id = NEW.evidence_id AND version = NEW.evidence_version AND content_hash = NEW.evidence_content_hash) THEN RAISE EXCEPTION 'Citation Evidence version is stale'; END IF;
          ELSIF TG_TABLE_NAME = 'draft_approval_decisions' THEN
            SELECT submitted_by_id INTO submitter FROM draft_approval_submissions WHERE tenant_id = NEW.tenant_id AND submission_id = NEW.submission_id;
            SELECT human_content_author_id INTO author_id FROM draft_versions WHERE tenant_id = NEW.tenant_id AND draft_version_id = NEW.draft_version_id;
            IF submitter IS NULL OR NEW.actor_id = submitter OR (author_id IS NOT NULL AND NEW.actor_id = author_id) THEN RAISE EXCEPTION 'Approval decision requires an independent natural person'; END IF;
          END IF;
          RETURN NEW;
        END; $$ LANGUAGE plpgsql
        """)
        for table_name in (
            "draft_versions",
            "draft_sections",
            "draft_citations",
            "draft_approval_decisions",
        ):
            op.execute(
                f"CREATE TRIGGER {table_name}_validate_insert BEFORE INSERT ON {table_name} FOR EACH ROW EXECUTE FUNCTION validate_plan06_insert()"
            )
        op.execute("""
        CREATE OR REPLACE FUNCTION validate_draft_review_task_state() RETURNS trigger AS $$
        BEGIN
          IF TG_OP = 'UPDATE' AND NEW.state_version <> OLD.state_version + 1 THEN RAISE EXCEPTION 'Review task state requires CAS version increment'; END IF;
          IF TG_OP = 'UPDATE' AND OLD.status IN ('resolved', 'cancelled', 'superseded') THEN RAISE EXCEPTION 'Terminal review task state is immutable'; END IF;
          RETURN NEW;
        END; $$ LANGUAGE plpgsql
        """)
        op.execute(
            "CREATE TRIGGER draft_review_task_states_validate BEFORE UPDATE ON draft_review_task_states FOR EACH ROW EXECUTE FUNCTION validate_draft_review_task_state()"
        )


def downgrade() -> None:
    raise RuntimeError(
        "0032_draft_compliance_export is forward-only: immutable Draft, approval, and export history must be corrected by a later migration"
    )
