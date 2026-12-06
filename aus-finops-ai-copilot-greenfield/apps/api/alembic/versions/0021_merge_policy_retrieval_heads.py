"""Merge the independent Policy retrieval migration branches.

Revision ID: 0021_policy_retrieval_merge
Revises: 0020_policy_lifecycle, 0016_official_source_entrypoint
"""

revision = "0021_policy_retrieval_merge"
down_revision = ("0020_policy_lifecycle", "0016_official_source_entrypoint")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record the merged migration graph; the parent revisions own all DDL."""


def downgrade() -> None:
    """Split the migration graph; the parent revisions own all DDL."""
