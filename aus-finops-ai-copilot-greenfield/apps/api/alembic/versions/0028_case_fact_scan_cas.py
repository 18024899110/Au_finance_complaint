"""Add the Facts-scan CAS version required by the Harness completion contract.

Revision ID: 0028_case_fact_scan_cas
Revises: 0027_agent_harness
"""

import sqlalchemy as sa
from alembic import op

revision = "0028_case_fact_scan_cas"
down_revision = "0027_agent_harness"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "case_fact_scans",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_check_constraint("ck_case_fact_scans_version", "case_fact_scans", "version > 0")


def downgrade() -> None:
    op.drop_constraint("ck_case_fact_scans_version", "case_fact_scans", type_="check")
    op.drop_column("case_fact_scans", "version")
