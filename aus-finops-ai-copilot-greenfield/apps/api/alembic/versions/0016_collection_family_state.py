"""Add authoritative current pointers for governed search Collection families.

Revision ID: 0016_collection_family_state
Revises: 0015_policy_retrieval
"""

import sqlalchemy as sa
from alembic import op

revision = "0016_collection_family_state"
down_revision = "0015_policy_retrieval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "search_collection_family_states",
        sa.Column("family", sa.String(64), primary_key=True),
        sa.Column("current_collection_version_id", sa.Uuid()),
        sa.Column("current_physical_collection", sa.String(256)),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint("version > 0", name="ck_collection_family_state_version"),
    )
    family_states = (
        "case_attachment_chunks",
        "tenant_policy_chunks",
        "official_policy_chunks",
        "tenant_experience_chunks",
    )
    op.bulk_insert(
        sa.table(
            "search_collection_family_states",
            sa.column("family", sa.String()),
            sa.column("version", sa.Integer()),
        ),
        [{"family": family, "version": 1} for family in family_states],
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_active_state = bind.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM search_collection_family_states "
        "WHERE current_collection_version_id IS NOT NULL)"
    ).scalar()
    if has_active_state:
        raise RuntimeError("Refusing downgrade: active Collection family state exists")
    op.drop_table("search_collection_family_states")
