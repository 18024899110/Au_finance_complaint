"""Add optimistic versioning to durable Outbox events.

The Dispatcher leases and settles an event in separate transactions. A version makes its
post-send settlement conditional on the same lease that was originally claimed.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "outbox_events",
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
    )
    op.alter_column("outbox_events", "version", server_default=None)
    op.create_check_constraint("ck_outbox_events_version", "outbox_events", "version > 0")


def downgrade() -> None:
    op.drop_constraint("ck_outbox_events_version", "outbox_events", type_="check")
    op.drop_column("outbox_events", "version")
