"""Add the controlled source-Case key needed for tenant-scoped candidate processing."""

import sqlalchemy as sa
from alembic import op

revision = "0042_experience_source_case"
down_revision = "0041_experience_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing Greenfield rows have never been eligible for history generation. The nullable
    # column permits a forward migration from any early development database; the service rejects
    # null rows, so it cannot weaken source authorization.
    op.add_column("experience_candidate_jobs", sa.Column("source_case_id", sa.Uuid(), nullable=True))
    op.create_index(
        "ix_experience_candidate_source_case",
        "experience_candidate_jobs",
        ["tenant_id", "source_case_id"],
    )


def downgrade() -> None:
    raise RuntimeError("Plan 07 experience history is forward-only; use a reviewed forward fix")
