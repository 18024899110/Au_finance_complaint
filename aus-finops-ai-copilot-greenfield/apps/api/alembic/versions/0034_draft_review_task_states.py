"""Enforce confirmed Draft review-task state semantics.

Revision ID: 0034_draft_review_task_states
Revises: 0033_draft_scope_hardening
"""

import sqlalchemy as sa
from alembic import op

revision = "0034_draft_review_task_states"
down_revision = "0033_draft_scope_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for column in (
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column("draft_version_id", sa.Uuid(), nullable=True),
        sa.Column("task_type", sa.String(32), nullable=True),
        sa.Column("domain_target_type", sa.String(64), nullable=True),
        sa.Column("domain_target_id", sa.Uuid(), nullable=True),
    ):
        op.add_column("draft_review_task_states", column)

    op.execute("""
        UPDATE draft_review_task_states state
        SET case_id = task.case_id,
            draft_version_id = task.draft_version_id,
            task_type = task.task_type,
            domain_target_type = task.domain_target_type,
            domain_target_id = task.domain_target_id
        FROM draft_review_tasks task
        WHERE state.tenant_id = task.tenant_id AND state.task_id = task.task_id
    """)
    for name, column_type in (
        ("case_id", sa.Uuid()),
        ("draft_version_id", sa.Uuid()),
        ("task_type", sa.String(32)),
        ("domain_target_type", sa.String(64)),
        ("domain_target_id", sa.Uuid()),
    ):
        op.alter_column("draft_review_task_states", name, existing_type=column_type, nullable=False)

    op.create_index(
        "uq_draft_review_task_open_target",
        "draft_review_task_states",
        ["tenant_id", "domain_target_type", "domain_target_id", "task_type"],
        unique=True,
        postgresql_where=sa.text("status IN ('open', 'assigned', 'in_review')"),
    )

    if op.get_bind().dialect.name != "postgresql":
        return

    op.execute("""
        CREATE OR REPLACE FUNCTION validate_draft_review_task_state() RETURNS trigger AS $$
        DECLARE task_record draft_review_tasks%ROWTYPE;
        BEGIN
          SELECT * INTO task_record
          FROM draft_review_tasks
          WHERE tenant_id = NEW.tenant_id AND task_id = NEW.task_id;
          IF NOT FOUND
             OR NEW.case_id <> task_record.case_id
             OR NEW.draft_version_id <> task_record.draft_version_id
             OR NEW.task_type <> task_record.task_type
             OR NEW.domain_target_type <> task_record.domain_target_type
             OR NEW.domain_target_id <> task_record.domain_target_id THEN
            RAISE EXCEPTION 'Review task state identity must match its immutable task';
          END IF;
          IF NEW.status NOT IN ('open', 'assigned', 'in_review', 'resolved', 'cancelled', 'superseded') THEN
            RAISE EXCEPTION 'Review task state is not recognized';
          END IF;
          IF TG_OP = 'UPDATE' THEN
            IF NEW.state_version <> OLD.state_version + 1 THEN
              RAISE EXCEPTION 'Review task state requires CAS version increment';
            END IF;
            IF OLD.status IN ('resolved', 'cancelled', 'superseded') THEN
              RAISE EXCEPTION 'Terminal review task state is immutable';
            END IF;
            IF (OLD.status, NEW.status) NOT IN (
              ('open', 'assigned'), ('open', 'cancelled'), ('open', 'superseded'),
              ('assigned', 'open'), ('assigned', 'in_review'), ('assigned', 'cancelled'), ('assigned', 'superseded'),
              ('in_review', 'assigned'), ('in_review', 'resolved'), ('in_review', 'cancelled'), ('in_review', 'superseded')
            ) THEN
              RAISE EXCEPTION 'Review task state transition is not allowed';
            END IF;
          END IF;
          RETURN NEW;
        END; $$ LANGUAGE plpgsql
    """)
    op.execute("DROP TRIGGER IF EXISTS draft_review_task_states_validate ON draft_review_task_states")
    op.execute("""
        CREATE TRIGGER draft_review_task_states_validate
        BEFORE INSERT OR UPDATE ON draft_review_task_states
        FOR EACH ROW EXECUTE FUNCTION validate_draft_review_task_state()
    """)


def downgrade() -> None:
    raise RuntimeError(
        "0034_draft_review_task_states is forward-only: review task audit and open-task safety must be preserved"
    )
