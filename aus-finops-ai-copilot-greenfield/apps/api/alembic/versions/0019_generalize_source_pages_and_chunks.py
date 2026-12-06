"""Allow authoritative page and chunk records for non-Case policy sources.

Revision ID: 0019_source_noncase
Revises: 0018_policy_upload_intake
"""

import sqlalchemy as sa
from alembic import op

revision = "0019_source_noncase"
down_revision = "0018_policy_upload_intake"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table_name, constraint_name in (
        ("source_pages", "fk_source_pages_tenant_case_source"),
        ("source_chunks", "fk_source_chunks_tenant_case_source"),
    ):
        op.drop_constraint(constraint_name, table_name, type_="foreignkey")
        op.alter_column(table_name, "case_id", existing_type=sa.Uuid(), nullable=True)
        op.create_foreign_key(
            f"fk_{table_name}_tenant_source",
            table_name,
            "evidence_sources",
            ["tenant_id", "source_id"],
            ["tenant_id", "source_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    for table_name in ("source_pages", "source_chunks"):
        if bind.exec_driver_sql(f"SELECT EXISTS (SELECT 1 FROM {table_name} WHERE case_id IS NULL)").scalar():
            raise RuntimeError(f"Refusing downgrade: {table_name} contains non-Case source records")
        op.drop_constraint(f"fk_{table_name}_tenant_source", table_name, type_="foreignkey")
        op.alter_column(table_name, "case_id", existing_type=sa.Uuid(), nullable=False)
        op.create_foreign_key(
            f"fk_{table_name}_tenant_case_source",
            table_name,
            "evidence_sources",
            ["tenant_id", "case_id", "source_id"],
            ["tenant_id", "case_id", "source_id"],
        )
