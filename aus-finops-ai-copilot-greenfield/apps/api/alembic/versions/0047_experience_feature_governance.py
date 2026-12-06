"""Bind tenant experience enablement to a reviewed configuration proposal.

The historical-experience feature remains disabled by default.  This migration only adds
metadata needed to prove a proposal's exact configuration and evaluation-report binding;
it never enables an existing tenant configuration.
"""


import sqlalchemy as sa
from alembic import op

revision = "0047_experience_feature"
down_revision = "0046_experience_usage_adoptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenant_experience_feature_configs", sa.Column("evaluation_report_id", sa.Uuid()))
    op.add_column("tenant_experience_feature_configs", sa.Column("evaluation_report_hash", sa.String(64)))
    op.add_column("tenant_experience_feature_configs", sa.Column("configuration_hash", sa.String(64)))
    op.add_column("tenant_experience_feature_configs", sa.Column("approval_request_id", sa.Uuid()))
    op.add_column("tenant_experience_feature_configs", sa.Column("operation_id", sa.Uuid()))
    op.add_column(
        "tenant_experience_feature_configs",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("tenant_experience_feature_configs", sa.Column("activated_at", sa.DateTime(timezone=True)))
    op.add_column(
        "tenant_experience_feature_configs",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index(
        "ix_tenant_experience_feature_config_state",
        "tenant_experience_feature_configs",
        ["tenant_id", "status", "enabled"],
    )


def downgrade() -> None:
    raise RuntimeError("Experience feature governance is forward-only; use a reviewed forward fix")
