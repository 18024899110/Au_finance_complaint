"""Add immutable Evidence conflict and Human Attestation records.

Revision ID: 0014_evidence_attest
Revises: 0013_evidence_events
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0014_evidence_attest"
down_revision = "0013_evidence_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evidence_source_view_receipts",
        sa.Column("source_view_receipt_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("case_id", UUID(as_uuid=True), nullable=False),
        sa.Column("source_id", UUID(as_uuid=True), nullable=False),
        sa.Column("source_version_id", UUID(as_uuid=True), nullable=False),
        sa.Column("viewer_id", UUID(as_uuid=True), nullable=False),
        sa.Column("viewed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "source_id"],
            ["evidence_sources.tenant_id", "evidence_sources.case_id", "evidence_sources.source_id"],
            name="fk_evidence_view_receipts_source",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "source_version_id"],
            [
                "evidence_source_versions.tenant_id",
                "evidence_source_versions.source_id",
                "evidence_source_versions.source_version_id",
            ],
            name="fk_evidence_view_receipts_source_version",
        ),
    )
    op.create_index(
        "ix_evidence_view_receipts_lookup",
        "evidence_source_view_receipts",
        ["tenant_id", "case_id", "source_id", "source_version_id", "viewer_id"],
    )
    op.create_table(
        "human_attestations",
        sa.Column("attestation_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("case_id", UUID(as_uuid=True), nullable=False),
        sa.Column("target_evidence_id", UUID(as_uuid=True), nullable=False),
        sa.Column("attestation_evidence_id", UUID(as_uuid=True), nullable=False),
        sa.Column("source_view_receipt_id", UUID(as_uuid=True), nullable=False),
        sa.Column("attester_id", UUID(as_uuid=True), nullable=False),
        sa.Column("external_system_category", sa.String(64), nullable=False),
        sa.Column("external_reference", sa.String(128), nullable=False),
        sa.Column("signed_statement", sa.Text(), nullable=False),
        sa.Column("signed_reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "target_evidence_id"],
            ["evidence_items.tenant_id", "evidence_items.case_id", "evidence_items.evidence_id"],
            name="fk_human_attestations_target",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "attestation_evidence_id"],
            ["evidence_items.tenant_id", "evidence_items.case_id", "evidence_items.evidence_id"],
            name="fk_human_attestations_item",
        ),
        sa.ForeignKeyConstraint(
            ["source_view_receipt_id"],
            ["evidence_source_view_receipts.source_view_receipt_id"],
            name="fk_human_attestations_view_receipt",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "case_id",
            "target_evidence_id",
            "attester_id",
            name="uq_human_attestation_reviewer_target",
        ),
    )
    op.create_index("ix_human_attestations_tenant_case", "human_attestations", ["tenant_id", "case_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION reject_evidence_attestation_mutation() RETURNS trigger AS $$
            BEGIN
              RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
            END;
            $$ LANGUAGE plpgsql
            """
        )
        for table_name in ("evidence_source_view_receipts", "human_attestations"):
            op.execute(
                f"""
                CREATE TRIGGER {table_name}_append_only
                  BEFORE UPDATE OR DELETE ON {table_name}
                  FOR EACH ROW EXECUTE FUNCTION reject_evidence_attestation_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    for table_name in ("human_attestations", "evidence_source_view_receipts"):
        if bind.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table_name})")).scalar():
            raise RuntimeError(f"Refusing downgrade: {table_name} contains audit data")
    if bind.dialect.name == "postgresql":
        for table_name in ("human_attestations", "evidence_source_view_receipts"):
            op.execute(f"DROP TRIGGER IF EXISTS {table_name}_append_only ON {table_name}")
        op.execute("DROP FUNCTION IF EXISTS reject_evidence_attestation_mutation()")
    op.drop_table("human_attestations")
    op.drop_table("evidence_source_view_receipts")
