"""Add exact first-fetch entrypoints to immutable official allowlist versions.

Revision ID: 0016_official_source_entrypoint
Revises: 0015_policy_retrieval
"""

import sqlalchemy as sa
from alembic import op

revision = "0016_official_source_entrypoint"
down_revision = "0015_policy_retrieval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing configuration versions cannot be safely backfilled from an origin and path prefix.
    # A null entrypoint remains non-fetchable until a new, approved version is created.
    op.add_column(
        "official_source_allowlist_versions",
        sa.Column("entrypoint_url", sa.String(length=2048), nullable=True),
    )
    op.create_check_constraint(
        "ck_allowlist_entrypoint_https",
        "official_source_allowlist_versions",
        "entrypoint_url IS NULL OR entrypoint_url ~ '^https://[^/]+/.+'",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_allowlist_entrypoint_https",
        "official_source_allowlist_versions",
        type_="check",
    )
    op.drop_column("official_source_allowlist_versions", "entrypoint_url")
