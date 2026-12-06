"""Persist Worker-only encrypted HTTP validators for official source sync.

Revision ID: 0026_official_validators
Revises: 0025_sync_job_active_unique
"""

import sqlalchemy as sa
from alembic import op

revision = "0026_official_validators"
down_revision = "0025_sync_job_active_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "official_source_conditional_validators",
        sa.Column("validator_id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "source_id",
            sa.Uuid(),
            sa.ForeignKey("official_source_allowlists.source_id"),
            nullable=False,
        ),
        sa.Column("source_config_version", sa.String(length=128), nullable=False),
        sa.Column("etag_ciphertext", sa.String(length=2048)),
        sa.Column("etag_key_ref", sa.String(length=256)),
        sa.Column("etag_fingerprint", sa.String(length=64)),
        sa.Column("last_modified", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(etag_ciphertext IS NULL AND etag_key_ref IS NULL AND etag_fingerprint IS NULL) OR "
            "(etag_ciphertext IS NOT NULL AND etag_key_ref IS NOT NULL AND etag_fingerprint IS NOT NULL)",
            name="ck_official_source_validator_etag_fields",
        ),
        sa.UniqueConstraint("source_id", "source_config_version", name="uq_official_source_validator"),
    )


def downgrade() -> None:
    raise RuntimeError("Forward-only migration: preserve conditional request continuity")
