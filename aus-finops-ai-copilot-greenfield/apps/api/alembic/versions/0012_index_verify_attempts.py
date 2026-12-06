"""Allow an append-only Strong readback record for every index attempt.

Revision ID: 0012_index_verify_attempts
Revises: 0011_search_index_verification
"""

from alembic import op

revision = "0012_index_verify_attempts"
down_revision = "0011_search_index_verification"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_index_verification_job", "search_index_verifications", type_="unique")
    op.create_index(
        "ix_index_verifications_job_verified_at",
        "search_index_verifications",
        ["job_id", "verified_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_index_verifications_job_verified_at", table_name="search_index_verifications")
    op.create_unique_constraint(
        "uq_index_verification_job", "search_index_verifications", ["job_id"]
    )
