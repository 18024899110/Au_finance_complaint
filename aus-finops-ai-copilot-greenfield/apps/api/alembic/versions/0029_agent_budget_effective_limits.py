"""Persist the immutable effective limits used by every Agent budget account.

Revision ID: 0029_agent_budget_limits
Revises: 0028_case_fact_scan_cas

Existing incomplete accounts stay NULL and are rejected by the new service rather than receiving
invented limits. New accounts always persist the approved effective limit map and its hash.
"""

import sqlalchemy as sa
from alembic import op

revision = "0029_agent_budget_limits"
down_revision = "0028_case_fact_scan_cas"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_budget_accounts", sa.Column("effective_limits", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_budget_accounts", "effective_limits")
