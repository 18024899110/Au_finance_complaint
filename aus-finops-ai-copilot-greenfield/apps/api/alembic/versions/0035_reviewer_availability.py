"""Add explicit reviewer availability for human-review task assignment.

Revision ID: 0035_reviewer_availability
Revises: 0034_draft_review_task_states
"""

import sqlalchemy as sa
from alembic import op

revision = "0035_reviewer_availability"
down_revision = "0034_draft_review_task_states"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reviewer_availability_states",
        sa.Column("membership_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("available_for_assignment", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("version >= 1", name="ck_reviewer_availability_version"),
        sa.ForeignKeyConstraint(
            ["membership_id"], ["tenant_memberships.membership_id"], name="fk_reviewer_availability_membership"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.tenant_id"], name="fk_reviewer_availability_tenant"
        ),
        sa.UniqueConstraint("tenant_id", "membership_id", name="uq_reviewer_availability"),
    )


def downgrade() -> None:
    raise RuntimeError("0035_reviewer_availability is forward-only")
