"""Protect active Collection pointers with a foreign key.

Revision ID: 0017_collection_state_fk
Revises: 0016_collection_family_state
"""

revision = "0017_collection_state_fk"
down_revision = "0016_collection_family_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op

    op.create_foreign_key(
        "fk_collection_family_state_current_version",
        "search_collection_family_states",
        "search_collection_versions",
        ["current_collection_version_id"],
        ["collection_version_id"],
    )


def downgrade() -> None:
    from alembic import op

    op.drop_constraint(
        "fk_collection_family_state_current_version",
        "search_collection_family_states",
        type_="foreignkey",
    )
