"""Replace the transient plaintext message column with protected content storage.

Revision ID: 0003_encrypt_messages
Revises: 0002_conversation_runtime
Create Date: 2026-08-16
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_encrypt_messages"
down_revision = "0002_conversation_runtime"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    message_count = bind.exec_driver_sql("SELECT count(*) FROM conversation_messages").scalar()
    if message_count:
        raise RuntimeError(
            "Refusing plaintext message migration: initialize an empty Greenfield database instead"
        )
    op.drop_column("conversation_messages", "content")
    op.add_column(
        "conversation_messages",
        sa.Column("content_ciphertext", sa.Text(), nullable=False),
    )
    op.add_column(
        "conversation_messages",
        sa.Column("content_key_ref", sa.String(length=256), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Refusing downgrade: protected conversation history must not be converted to plaintext")
