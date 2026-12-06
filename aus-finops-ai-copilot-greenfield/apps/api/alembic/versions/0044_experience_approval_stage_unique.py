"""Prevent competing decisions for a single immutable experience review stage."""

from alembic import op

revision = "0044_experience_stage_unique"
down_revision = "0043_experience_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_experience_approval_version_stage",
        "experience_approvals",
        ["version_id", "stage"],
    )


def downgrade() -> None:
    raise RuntimeError("Plan 07 experience history is forward-only; use a reviewed forward fix")
