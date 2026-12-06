"""Add a controlled display name to the human identity projection.

The field is presentation-only. Authentication, tenant scope and approval identity remain
database-backed and are never derived from this value.
"""

import sqlalchemy as sa
from alembic import op

revision = "0039_user_display_name"
down_revision = "0038_review_task_assignment"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    user_columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
    column_was_added = "display_name" not in user_columns
    if column_was_added:
        op.add_column("users", sa.Column("display_name", sa.String(length=160), nullable=True))
    op.execute(
        "UPDATE users SET display_name = 'Authorized operator' WHERE display_name IS NULL"
    )
    if column_was_added:
        op.alter_column(
            "users",
            "display_name",
            existing_type=sa.String(length=160),
            nullable=False,
            server_default="Authorized operator",
        )


def downgrade() -> None:
    op.drop_column("users", "display_name")
