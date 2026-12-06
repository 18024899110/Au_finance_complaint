"""Harden Plan 06 tenant-leading references after the expand migration.

Revision ID: 0033_draft_scope_hardening
Revises: 0032_draft_compliance_export
"""

from alembic import op

revision = "0033_draft_scope_hardening"
down_revision = "0032_draft_compliance_export"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A state lives in a separate CAS projection. A partial unique index on the immutable task
    # identity cannot express "open" without inventing lifecycle values, and would incorrectly
    # prevent a replacement task after resolution.
    op.drop_index("uq_open_draft_review_task", table_name="draft_review_tasks")

    foreign_keys: tuple[tuple[str, str, str, list[str], list[str]], ...] = (
        (
            "fk_compliance_disposition_draft",
            "compliance_finding_dispositions",
            "draft_versions",
            ["tenant_id", "draft_version_id"],
            ["tenant_id", "draft_version_id"],
        ),
        (
            "fk_compliance_disposition_evaluation",
            "compliance_finding_dispositions",
            "compliance_evaluations",
            ["tenant_id", "evaluation_id"],
            ["tenant_id", "evaluation_id"],
        ),
        (
            "fk_draft_review_task_case",
            "draft_review_tasks",
            "cases",
            ["tenant_id", "case_id"],
            ["tenant_id", "case_id"],
        ),
        (
            "fk_draft_submission_case",
            "draft_approval_submissions",
            "cases",
            ["tenant_id", "case_id"],
            ["tenant_id", "case_id"],
        ),
        (
            "fk_draft_decision_evaluation",
            "draft_approval_decisions",
            "compliance_evaluations",
            ["tenant_id", "compliance_evaluation_id"],
            ["tenant_id", "evaluation_id"],
        ),
        (
            "fk_export_job_case",
            "export_jobs",
            "cases",
            ["tenant_id", "case_id"],
            ["tenant_id", "case_id"],
        ),
        (
            "fk_export_artifact_draft",
            "export_artifacts",
            "draft_versions",
            ["tenant_id", "draft_version_id"],
            ["tenant_id", "draft_version_id"],
        ),
        (
            "fk_export_artifact_approval",
            "export_artifacts",
            "draft_approval_decisions",
            ["tenant_id", "approval_decision_id"],
            ["tenant_id", "decision_id"],
        ),
        (
            "fk_export_grant_approval",
            "export_download_grants",
            "draft_approval_decisions",
            ["tenant_id", "approval_decision_id"],
            ["tenant_id", "decision_id"],
        ),
    )
    for name, source, target, local, remote in foreign_keys:
        op.create_foreign_key(name, source, target, local, remote)

    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
        CREATE OR REPLACE FUNCTION validate_plan06_approval_decision() RETURNS trigger AS $$
        DECLARE submission_draft uuid; submission_hash text; submission_evaluation uuid;
        DECLARE submission_basis_hash text; submitter uuid; author_id uuid;
        BEGIN
          SELECT draft_version_id, content_hash, compliance_evaluation_id, basis_snapshot_hash, submitted_by_id
          INTO submission_draft, submission_hash, submission_evaluation, submission_basis_hash, submitter
          FROM draft_approval_submissions
          WHERE tenant_id = NEW.tenant_id AND submission_id = NEW.submission_id;
          SELECT human_content_author_id INTO author_id
          FROM draft_versions WHERE tenant_id = NEW.tenant_id AND draft_version_id = NEW.draft_version_id;
          IF submitter IS NULL OR NEW.draft_version_id <> submission_draft
             OR NEW.content_hash <> submission_hash
             OR NEW.compliance_evaluation_id <> submission_evaluation
             OR NEW.basis_snapshot_hash <> submission_basis_hash THEN
            RAISE EXCEPTION 'Approval decision must match its exact submission';
          END IF;
          IF NEW.actor_id = submitter OR (author_id IS NOT NULL AND NEW.actor_id = author_id) THEN
            RAISE EXCEPTION 'Approval decision requires an independent natural person';
          END IF;
          RETURN NEW;
        END; $$ LANGUAGE plpgsql
        """)
        op.execute(
            "DROP TRIGGER IF EXISTS draft_approval_decisions_validate_insert ON draft_approval_decisions"
        )
        op.execute(
            "CREATE TRIGGER draft_approval_decisions_validate_insert BEFORE INSERT ON draft_approval_decisions FOR EACH ROW EXECUTE FUNCTION validate_plan06_approval_decision()"
        )


def downgrade() -> None:
    raise RuntimeError(
        "0033_draft_scope_hardening is forward-only: removing tenant scope or approval integrity constraints is not safe"
    )
