"""Allow only the current assignee projection to change on review tasks.

Revision ID: 0038_review_task_assignment
Revises: 0037_plan06_trigger_branch_fix
"""

from alembic import op

revision = "0038_review_task_assignment"
down_revision = "0037_plan06_trigger_branch_fix"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP TRIGGER IF EXISTS draft_review_tasks_append_only ON draft_review_tasks")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION validate_draft_review_task_assignment() RETURNS trigger AS $$
        BEGIN
          IF NEW.task_id IS DISTINCT FROM OLD.task_id
             OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
             OR NEW.case_id IS DISTINCT FROM OLD.case_id
             OR NEW.draft_version_id IS DISTINCT FROM OLD.draft_version_id
             OR NEW.task_type IS DISTINCT FROM OLD.task_type
             OR NEW.domain_target_type IS DISTINCT FROM OLD.domain_target_type
             OR NEW.domain_target_id IS DISTINCT FROM OLD.domain_target_id
             OR NEW.snapshot_hash IS DISTINCT FROM OLD.snapshot_hash
             OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'Draft review task identity is immutable';
          END IF;
          RETURN NEW;
        END; $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER draft_review_tasks_assignment_only BEFORE UPDATE ON draft_review_tasks "
        "FOR EACH ROW EXECUTE FUNCTION validate_draft_review_task_assignment()"
    )


def downgrade() -> None:
    raise RuntimeError(
        "0038_review_task_assignment is forward-only: the current review assignee is required for workflow recovery"
    )
