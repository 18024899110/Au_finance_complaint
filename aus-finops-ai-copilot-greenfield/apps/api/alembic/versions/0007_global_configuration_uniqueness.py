"""Enforce global configuration uniqueness even when tenant_id is NULL.

Revision ID: 0007_global_config_unique
Revises: 0006_run_operations
Create Date: 2026-08-16
"""

from alembic import op

revision = "0007_global_config_unique"
down_revision = "0006_run_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_global_config_version "
        "ON configuration_versions (key, version) WHERE tenant_id IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_global_active_configuration "
        "ON active_configurations (key) WHERE tenant_id IS NULL"
    )


def downgrade() -> None:
    raise RuntimeError("Refusing downgrade: global configuration uniqueness is a safety invariant")
