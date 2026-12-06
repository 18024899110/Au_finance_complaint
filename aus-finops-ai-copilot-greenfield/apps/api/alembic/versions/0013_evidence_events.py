"""Add append-only Evidence Ledger event records.

Revision ID: 0013_evidence_events
Revises: 0012_index_verify_attempts
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0013_evidence_events"
down_revision = "0012_index_verify_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evidence_events",
        sa.Column("event_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("case_id", UUID(as_uuid=True), nullable=False),
        sa.Column("evidence_id", UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", UUID(as_uuid=True), nullable=True),
        sa.Column("proposal_id", UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("created_by_type", sa.String(32), nullable=False),
        sa.Column("created_by_id", UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "evidence_id"],
            ["evidence_items.tenant_id", "evidence_items.case_id", "evidence_items.evidence_id"],
            name="fk_evidence_events_item",
        ),
    )
    op.create_index("ix_evidence_events_tenant_case", "evidence_events", ["tenant_id", "case_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION reject_evidence_event_mutation() RETURNS trigger AS $$
            BEGIN
              RAISE EXCEPTION 'evidence_events is append-only';
            END;
            $$ LANGUAGE plpgsql
            """
        )
        op.execute(
            """
            CREATE TRIGGER evidence_events_append_only
              BEFORE UPDATE OR DELETE ON evidence_events
              FOR EACH ROW EXECUTE FUNCTION reject_evidence_event_mutation();
            """
        )


def downgrade() -> None:
    op.drop_table("evidence_events")
