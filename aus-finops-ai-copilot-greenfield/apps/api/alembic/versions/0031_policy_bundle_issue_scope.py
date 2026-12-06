"""Associate Policy retrieval Bundles with their structured issue."""

import sqlalchemy as sa
from alembic import op

revision = "0031_policy_bundle_issue_scope"
down_revision = "0030_summary_run_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("retrieval_bundles", sa.Column("policy_issue_id", sa.Uuid(), nullable=True))
    op.create_index(
        "ix_retrieval_bundles_policy_issue_scope",
        "retrieval_bundles",
        ["tenant_id", "case_id", "run_id", "turn_id", "policy_issue_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_retrieval_bundles_policy_issue_scope", table_name="retrieval_bundles")
    op.drop_column("retrieval_bundles", "policy_issue_id")
