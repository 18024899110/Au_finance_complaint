"""Record the creating Run for newly produced Conversation summaries.

Revision ID: 0030_summary_run_audit
Revises: 0029_agent_budget_limits

Existing rows remain nullable because their origin cannot be reconstructed safely. The summary
service rejects such legacy metadata for runtime use; new rows always reference one trusted Run.
"""

import sqlalchemy as sa
from alembic import op

revision = "0030_summary_run_audit"
down_revision = "0029_agent_budget_limits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "conversation_summaries",
        sa.Column("created_by_run_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_conversation_summaries_tenant_created_by_run",
        "conversation_summaries",
        "agent_runs",
        ["tenant_id", "created_by_run_id"],
        ["tenant_id", "run_id"],
    )
    op.create_unique_constraint(
        "uq_conversation_summaries_tenant_created_by_run",
        "conversation_summaries",
        ["tenant_id", "created_by_run_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_conversation_summaries_tenant_created_by_run",
        "conversation_summaries",
        type_="unique",
    )
    op.drop_constraint(
        "fk_conversation_summaries_tenant_created_by_run",
        "conversation_summaries",
        type_="foreignkey",
    )
    op.drop_column("conversation_summaries", "created_by_run_id")
