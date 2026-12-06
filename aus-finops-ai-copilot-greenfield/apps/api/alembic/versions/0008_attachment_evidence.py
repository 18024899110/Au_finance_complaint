"""Create authoritative attachment, source, index, and Evidence Ledger tables.

The Greenfield database has no legacy attachment table to backfill. OCR quality is intentionally
stored only per sanitized PDF page as ``normal`` or ``low_confidence_ocr``; no block_confidence,
word confidence, or table-cell confidence column exists.

Revision ID: 0008_attachment_evidence
Revises: 0007_global_config_unique
Create Date: 2026-08-16
"""

import hashlib
from uuid import UUID as NativeUUID

import sqlalchemy as sa
from alembic import op

revision = "0008_attachment_evidence"
down_revision = "0007_global_config_unique"
branch_labels = None
depends_on = None

UUID = sa.Uuid()
NOW = sa.text("CURRENT_TIMESTAMP")
ATTACHMENT_STATUSES = (
    "'legacy_reference', 'uploaded', 'scanning', 'parsing', 'ocr', 'indexing', 'ready', "
    "'ready_with_warning', 'quarantined', 'failed'"
)


def _lease_check(name: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(
        "(lease_owner IS NULL AND lease_token IS NULL AND lease_expires_at IS NULL "
        "AND heartbeat_at IS NULL) OR (lease_owner IS NOT NULL AND lease_token IS NOT NULL "
        "AND lease_expires_at IS NOT NULL AND heartbeat_at IS NOT NULL)",
        name=name,
    )


def _create_append_only_trigger(table_name: str) -> None:
    op.execute(
        f"""
        CREATE TRIGGER {table_name}_immutable
          BEFORE UPDATE OR DELETE ON {table_name}
          FOR EACH ROW EXECUTE FUNCTION reject_attachment_ledger_mutation();
        """
    )


def upgrade() -> None:
    op.create_unique_constraint("uq_cases_tenant_case", "cases", ["tenant_id", "case_id"])
    op.create_table(
        "migration_runs",
        sa.Column("migration_run_id", UUID, primary_key=True),
        sa.Column("migration_key", sa.String(64), nullable=False),
        sa.Column("input_checksum", sa.String(64), nullable=False),
        sa.Column("record_counts", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("migration_key", name="uq_migration_runs_key"),
    )
    op.create_table(
        "evidence_sources",
        sa.Column("source_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("case_id", UUID, nullable=True),
        sa.Column("source_kind", sa.String(32), nullable=False),
        sa.Column("source_role", sa.String(32), nullable=False),
        sa.Column("current_source_version_id", UUID, nullable=True),
        sa.Column("lifecycle_status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_by_type", sa.String(32), nullable=False),
        sa.Column("created_by_id", UUID, nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("version > 0", name="ck_evidence_sources_version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.case_id"],
            name="fk_evidence_sources_tenant_case",
        ),
        sa.UniqueConstraint("tenant_id", "source_id", name="uq_evidence_sources_tenant_source"),
        sa.UniqueConstraint("tenant_id", "case_id", "source_id", name="uq_evidence_sources_case_source"),
    )
    op.create_index("ix_evidence_sources_tenant_case", "evidence_sources", ["tenant_id", "case_id"])
    op.create_table(
        "evidence_source_versions",
        sa.Column("source_version_id", UUID, primary_key=True),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("raw_storage_ref", sa.String(512), nullable=True),
        sa.Column("sanitized_storage_ref", sa.String(512), nullable=True),
        sa.Column("submitted_mime_type", sa.String(128), nullable=True),
        sa.Column("detected_mime_type", sa.String(128), nullable=True),
        sa.Column("original_checksum", sa.String(64), nullable=True),
        sa.Column("sanitized_checksum", sa.String(64), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("processing_status", sa.String(32), nullable=False),
        sa.Column("extraction_quality", sa.String(32), nullable=True),
        sa.Column("processing_config_version", sa.String(128), nullable=True),
        sa.Column("supersedes_source_version_id", UUID, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("version_number > 0", name="ck_source_versions_number_positive"),
        sa.CheckConstraint("page_count IS NULL OR page_count > 0", name="ck_source_versions_pages_positive"),
        sa.CheckConstraint(
            f"processing_status IN ({ATTACHMENT_STATUSES})",
            name="ck_source_versions_processing_status",
        ),
        sa.CheckConstraint(
            "extraction_quality IS NULL OR extraction_quality IN ('normal', 'low_confidence_ocr')",
            name="ck_source_versions_quality",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["evidence_sources.tenant_id", "evidence_sources.source_id"],
            name="fk_source_versions_tenant_source",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "supersedes_source_version_id"],
            [
                "evidence_source_versions.tenant_id",
                "evidence_source_versions.source_id",
                "evidence_source_versions.source_version_id",
            ],
            name="fk_source_versions_supersedes",
        ),
        sa.UniqueConstraint("source_id", "version_number", name="uq_source_versions_number"),
        sa.UniqueConstraint("tenant_id", "source_version_id", name="uq_source_versions_tenant_version"),
        sa.UniqueConstraint(
            "tenant_id", "source_id", "source_version_id", name="uq_source_versions_tenant_source_version"
        ),
    )
    op.create_index(
        "ix_source_versions_tenant_source", "evidence_source_versions", ["tenant_id", "source_id"]
    )
    op.create_foreign_key(
        "fk_evidence_sources_current_version",
        "evidence_sources",
        "evidence_source_versions",
        ["tenant_id", "source_id", "current_source_version_id"],
        ["tenant_id", "source_id", "source_version_id"],
    )
    op.create_table(
        "case_attachments",
        sa.Column("attachment_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("current_source_version_id", UUID, nullable=True),
        sa.Column("pending_source_version_id", UUID, nullable=True),
        sa.Column("processing_status", sa.String(32), nullable=False, server_default="uploaded"),
        sa.Column("lifecycle_status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("encrypted_display_metadata_ref", sa.String(512), nullable=True),
        sa.Column("authoritative_bytes", sa.BigInteger(), nullable=True),
        sa.Column("authoritative_page_count", sa.Integer(), nullable=True),
        sa.Column("extraction_quality", sa.String(32), nullable=True),
        sa.Column("client_request_id", sa.String(128), nullable=False),
        sa.Column("failure_code", sa.String(64), nullable=True),
        sa.Column("warning_codes", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("version > 0", name="ck_case_attachments_version_positive"),
        sa.CheckConstraint(
            "authoritative_bytes IS NULL OR authoritative_bytes >= 0",
            name="ck_case_attachments_bytes_nonnegative",
        ),
        sa.CheckConstraint(
            "authoritative_page_count IS NULL OR authoritative_page_count > 0",
            name="ck_case_attachments_pages_positive",
        ),
        sa.CheckConstraint(
            f"processing_status IN ({ATTACHMENT_STATUSES})",
            name="ck_case_attachments_processing_status",
        ),
        sa.CheckConstraint(
            "lifecycle_status IN ('active', 'superseded', 'withdrawn', 'rejected_limit')",
            name="ck_case_attachments_lifecycle",
        ),
        sa.CheckConstraint(
            "extraction_quality IS NULL OR extraction_quality IN ('normal', 'low_confidence_ocr')",
            name="ck_case_attachments_quality",
        ),
        sa.CheckConstraint(
            "current_source_version_id IS NULL OR pending_source_version_id IS NULL "
            "OR current_source_version_id <> pending_source_version_id",
            name="ck_case_attachments_distinct_versions",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.case_id"],
            name="fk_case_attachments_tenant_case",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["evidence_sources.tenant_id", "evidence_sources.source_id"],
            name="fk_case_attachments_tenant_source",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "current_source_version_id"],
            [
                "evidence_source_versions.tenant_id",
                "evidence_source_versions.source_id",
                "evidence_source_versions.source_version_id",
            ],
            name="fk_case_attachments_current_version",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "pending_source_version_id"],
            [
                "evidence_source_versions.tenant_id",
                "evidence_source_versions.source_id",
                "evidence_source_versions.source_version_id",
            ],
            name="fk_case_attachments_pending_version",
        ),
        sa.UniqueConstraint("tenant_id", "case_id", "client_request_id", name="uq_attachments_client_request"),
        sa.UniqueConstraint(
            "tenant_id", "case_id", "attachment_id", name="uq_case_attachments_tenant_case"
        ),
    )
    op.create_index("ix_case_attachments_tenant_case", "case_attachments", ["tenant_id", "case_id"])
    op.create_index(
        "uq_active_attachment_source",
        "case_attachments",
        ["tenant_id", "case_id", "source_id"],
        unique=True,
        postgresql_where=sa.text("lifecycle_status = 'active'"),
    )
    op.create_table(
        "source_pages",
        sa.Column("page_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("canonical_text", sa.Text(), nullable=False),
        sa.Column("search_text", sa.Text(), nullable=False),
        sa.Column("canonical_text_hash", sa.String(64), nullable=False),
        sa.Column("search_text_hash", sa.String(64), nullable=False),
        sa.Column("quality", sa.String(32), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("ocr_engine", sa.String(128), nullable=True),
        sa.Column("ocr_engine_version", sa.String(128), nullable=True),
        sa.Column("preprocessing_config_version", sa.String(128), nullable=True),
        sa.Column("processing_manifest_ref", sa.String(512), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("structure_locator", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("page_number > 0", name="ck_source_pages_number_positive"),
        sa.CheckConstraint("quality IN ('normal', 'low_confidence_ocr')", name="ck_source_pages_quality"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "source_id"],
            [
                "evidence_sources.tenant_id",
                "evidence_sources.case_id",
                "evidence_sources.source_id",
            ],
            name="fk_source_pages_tenant_case_source",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "source_version_id"],
            [
                "evidence_source_versions.tenant_id",
                "evidence_source_versions.source_id",
                "evidence_source_versions.source_version_id",
            ],
            name="fk_source_pages_source_version",
        ),
        sa.UniqueConstraint("source_version_id", "page_number", name="uq_source_pages_number"),
    )
    op.create_index(
        "ix_source_pages_tenant_case_version",
        "source_pages",
        ["tenant_id", "case_id", "source_version_id"],
    )
    op.create_table(
        "source_chunks",
        sa.Column("chunk_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("chunk_kind", sa.String(16), nullable=False),
        sa.Column("parent_chunk_id", UUID, nullable=True),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("canonical_text", sa.Text(), nullable=False),
        sa.Column("search_text", sa.Text(), nullable=False),
        sa.Column("canonical_text_hash", sa.String(64), nullable=False),
        sa.Column("search_text_hash", sa.String(64), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("first_page_number", sa.Integer(), nullable=False),
        sa.Column("last_page_number", sa.Integer(), nullable=False),
        sa.Column("locator", sa.JSON(), nullable=False),
        sa.Column("extraction_quality", sa.String(32), nullable=False),
        sa.Column("chunk_config_version", sa.String(128), nullable=False),
        sa.Column("search_projection_config_version", sa.String(128), nullable=False),
        sa.Column("lifecycle_status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("index_visibility", sa.String(32), nullable=False, server_default="staged"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("chunk_kind IN ('parent', 'child')", name="ck_source_chunks_kind"),
        sa.CheckConstraint("ordinal > 0", name="ck_source_chunks_ordinal_positive"),
        sa.CheckConstraint("token_count >= 0", name="ck_source_chunks_tokens_nonnegative"),
        sa.CheckConstraint(
            "first_page_number > 0 AND last_page_number >= first_page_number",
            name="ck_source_chunks_page_range",
        ),
        sa.CheckConstraint(
            "extraction_quality IN ('normal', 'low_confidence_ocr')",
            name="ck_source_chunks_quality",
        ),
        sa.CheckConstraint(
            "lifecycle_status IN ('active', 'superseded', 'withdrawn')",
            name="ck_source_chunks_lifecycle",
        ),
        sa.CheckConstraint(
            "index_visibility IN ('staged', 'searchable', 'retired')",
            name="ck_source_chunks_index_visibility",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "source_id"],
            [
                "evidence_sources.tenant_id",
                "evidence_sources.case_id",
                "evidence_sources.source_id",
            ],
            name="fk_source_chunks_tenant_case_source",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "source_version_id"],
            [
                "evidence_source_versions.tenant_id",
                "evidence_source_versions.source_id",
                "evidence_source_versions.source_version_id",
            ],
            name="fk_source_chunks_source_version",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_version_id", "parent_chunk_id"],
            ["source_chunks.tenant_id", "source_chunks.source_version_id", "source_chunks.chunk_id"],
            name="fk_source_chunks_parent_same_version",
        ),
        sa.UniqueConstraint("source_version_id", "chunk_kind", "ordinal", name="uq_source_chunks_ordinal"),
        sa.UniqueConstraint(
            "tenant_id", "source_version_id", "chunk_id", name="uq_source_chunks_tenant_version_chunk"
        ),
    )
    op.create_index(
        "ix_source_chunks_tenant_case_version",
        "source_chunks",
        ["tenant_id", "case_id", "source_version_id"],
    )
    op.create_table(
        "source_chunk_relations",
        sa.Column("relation_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("from_chunk_id", UUID, nullable=False),
        sa.Column("to_chunk_id", UUID, nullable=False),
        sa.Column("relation_type", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint(
            "relation_type IN ('parent_of', 'previous', 'next')", name="ck_chunk_relations_type"
        ),
        sa.CheckConstraint("from_chunk_id <> to_chunk_id", name="ck_chunk_relations_distinct_endpoints"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_version_id", "from_chunk_id"],
            ["source_chunks.tenant_id", "source_chunks.source_version_id", "source_chunks.chunk_id"],
            name="fk_chunk_relations_from_same_version",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_version_id", "to_chunk_id"],
            ["source_chunks.tenant_id", "source_chunks.source_version_id", "source_chunks.chunk_id"],
            name="fk_chunk_relations_to_same_version",
        ),
        sa.UniqueConstraint(
            "source_version_id", "from_chunk_id", "to_chunk_id", "relation_type", name="uq_chunk_relation"
        ),
    )
    op.create_table(
        "attachment_processing_jobs",
        sa.Column("processing_job_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("attachment_id", UUID, nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("current_stage", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("lease_owner", sa.String(128), nullable=True),
        sa.Column("lease_token", UUID, nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("attempts >= 0 AND version > 0", name="ck_processing_jobs_counts"),
        _lease_check("ck_processing_jobs_lease_pairing"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "attachment_id"],
            ["case_attachments.tenant_id", "case_attachments.case_id", "case_attachments.attachment_id"],
            name="fk_processing_jobs_attachment",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "source_version_id"],
            [
                "evidence_source_versions.tenant_id",
                "evidence_source_versions.source_id",
                "evidence_source_versions.source_version_id",
            ],
            name="fk_processing_jobs_source_version",
        ),
        sa.UniqueConstraint("source_version_id", name="uq_processing_job_source_version"),
    )
    op.create_index(
        "ix_processing_jobs_watchdog",
        "attachment_processing_jobs",
        ["status", "lease_expires_at", "available_at"],
    )
    op.create_table(
        "attachment_processing_attempts",
        sa.Column("attempt_id", UUID, primary_key=True),
        sa.Column("processing_job_id", UUID, sa.ForeignKey("attachment_processing_jobs.processing_job_id"), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(128), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("attempt_number > 0", name="ck_processing_attempt_number_positive"),
        sa.UniqueConstraint("processing_job_id", "attempt_number", name="uq_processing_attempt_number"),
    )
    op.create_table(
        "attachment_safety_findings",
        sa.Column("finding_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("finding_type", sa.String(64), nullable=False),
        sa.Column("location", sa.String(256), nullable=True),
        sa.Column("detector_version", sa.String(128), nullable=False),
        sa.Column("reviewability", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(32), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_version_id"],
            ["evidence_source_versions.tenant_id", "evidence_source_versions.source_version_id"],
            name="fk_safety_findings_source_version",
        ),
    )
    op.create_table(
        "attachment_quarantine_reviews",
        sa.Column("quarantine_review_id", UUID, primary_key=True),
        sa.Column("approval_request_id", UUID, sa.ForeignKey("approval_requests.request_id"), nullable=False),
        sa.Column("source_version_id", UUID, sa.ForeignKey("evidence_source_versions.source_version_id"), nullable=False),
        sa.Column("requester_id", UUID, nullable=False),
        sa.Column("reviewer_id", UUID, nullable=False),
        sa.Column("disposition", sa.String(32), nullable=False),
        sa.Column("signed_reason", sa.Text(), nullable=False),
        sa.Column("safe_preview_view_proof", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("requester_id <> reviewer_id", name="ck_quarantine_review_distinct_people"),
        sa.UniqueConstraint("approval_request_id", name="uq_quarantine_review_approval"),
    )
    op.create_table(
        "search_index_jobs",
        sa.Column("job_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("operation", sa.String(32), nullable=False),
        sa.Column("collection_family", sa.String(64), nullable=False),
        sa.Column("physical_collection", sa.String(256), nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("chunk_id", UUID, nullable=True),
        sa.Column("expected_content_hash", sa.String(64), nullable=False),
        sa.Column("embedding_config_version", sa.String(128), nullable=False),
        sa.Column("retrieval_config_version", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("lease_owner", sa.String(128), nullable=True),
        sa.Column("lease_token", UUID, nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("attempts >= 0 AND version > 0", name="ck_search_jobs_counts"),
        _lease_check("ck_search_jobs_lease_pairing"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "source_version_id"],
            [
                "evidence_source_versions.tenant_id",
                "evidence_source_versions.source_id",
                "evidence_source_versions.source_version_id",
            ],
            name="fk_search_jobs_source_version",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_version_id", "chunk_id"],
            ["source_chunks.tenant_id", "source_chunks.source_version_id", "source_chunks.chunk_id"],
            name="fk_search_jobs_chunk",
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_search_index_job_idempotency"),
    )
    op.create_index(
        "ix_search_jobs_watchdog",
        "search_index_jobs",
        ["status", "lease_expires_at", "available_at"],
    )
    op.create_table(
        "search_index_job_attempts",
        sa.Column("attempt_id", UUID, primary_key=True),
        sa.Column("job_id", UUID, sa.ForeignKey("search_index_jobs.job_id"), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(128), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("attempt_number > 0", name="ck_search_attempt_number_positive"),
        sa.UniqueConstraint("job_id", "attempt_number", name="uq_search_attempt_number"),
    )
    op.create_table(
        "source_index_manifests",
        sa.Column("manifest_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("expected_child_count", sa.Integer(), nullable=False),
        sa.Column("aggregate_identity_hash", sa.String(64), nullable=False),
        sa.Column("aggregate_content_hash", sa.String(64), nullable=False),
        sa.Column("collection_family", sa.String(64), nullable=False),
        sa.Column("physical_collection", sa.String(256), nullable=False),
        sa.Column("embedding_config_version", sa.String(128), nullable=False),
        sa.Column("retrieval_config_version", sa.String(128), nullable=False),
        sa.Column("staged_verified_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("searchable_verified_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reconciliation_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("proof_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint(
            "expected_child_count >= 0 AND staged_verified_count >= 0 AND searchable_verified_count >= 0",
            name="ck_source_manifest_counts_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "source_version_id"],
            [
                "evidence_source_versions.tenant_id",
                "evidence_source_versions.source_id",
                "evidence_source_versions.source_version_id",
            ],
            name="fk_source_manifest_source_version",
        ),
    )
    op.create_index(
        "uq_active_source_index_manifest",
        "source_index_manifests",
        [
            "tenant_id",
            "source_version_id",
            "embedding_config_version",
            "retrieval_config_version",
            "physical_collection",
        ],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_table(
        "evidence_items",
        sa.Column("evidence_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("source_version_id", UUID, nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("claim_type", sa.String(32), nullable=False),
        sa.Column("verification_status", sa.String(32), nullable=False),
        sa.Column("extraction_quality", sa.String(32), nullable=True),
        sa.Column("materiality", sa.String(32), nullable=False),
        sa.Column("lifecycle_status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("locator", sa.JSON(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_type", sa.String(32), nullable=False),
        sa.Column("created_by_id", UUID, nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("version > 0", name="ck_evidence_items_version_positive"),
        sa.CheckConstraint(
            "verification_status IN ('verified', 'unverified', 'disputed')",
            name="ck_evidence_items_verification",
        ),
        sa.CheckConstraint("materiality IN ('low', 'medium', 'high')", name="ck_evidence_items_materiality"),
        sa.CheckConstraint(
            "lifecycle_status IN ('active', 'superseded')", name="ck_evidence_items_lifecycle"
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from",
            name="ck_evidence_items_valid_window",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "source_id"],
            [
                "evidence_sources.tenant_id",
                "evidence_sources.case_id",
                "evidence_sources.source_id",
            ],
            name="fk_evidence_items_source_case",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id", "source_version_id"],
            [
                "evidence_source_versions.tenant_id",
                "evidence_source_versions.source_id",
                "evidence_source_versions.source_version_id",
            ],
            name="fk_evidence_items_source_version",
        ),
        sa.UniqueConstraint("tenant_id", "case_id", "evidence_id", name="uq_evidence_items_tenant_case"),
    )
    op.create_index("ix_evidence_items_tenant_case", "evidence_items", ["tenant_id", "case_id"])
    op.create_table(
        "evidence_relations",
        sa.Column("relation_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("from_evidence_id", UUID, nullable=False),
        sa.Column("to_evidence_id", UUID, nullable=False),
        sa.Column("relation_type", sa.String(32), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("created_by_type", sa.String(32), nullable=False),
        sa.Column("created_by_id", UUID, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("from_evidence_id <> to_evidence_id", name="ck_evidence_relations_distinct"),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_evidence_relations_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "from_evidence_id"],
            ["evidence_items.tenant_id", "evidence_items.case_id", "evidence_items.evidence_id"],
            name="fk_evidence_relations_from_case",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "to_evidence_id"],
            ["evidence_items.tenant_id", "evidence_items.case_id", "evidence_items.evidence_id"],
            name="fk_evidence_relations_to_case",
        ),
    )
    op.create_table(
        "draft_citations",
        sa.Column("citation_id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("case_id", UUID, nullable=False),
        sa.Column("draft_version_ref", UUID, nullable=False),
        sa.Column("claim_hash", sa.String(64), nullable=False),
        sa.Column("span_hash", sa.String(64), nullable=False),
        sa.Column("evidence_id", UUID, nullable=False),
        sa.Column("citation_role", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "evidence_id"],
            ["evidence_items.tenant_id", "evidence_items.case_id", "evidence_items.evidence_id"],
            name="fk_draft_citations_evidence_case",
        ),
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION reject_attachment_ledger_mutation() RETURNS trigger AS $$
            BEGIN
              RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
            END;
            $$ LANGUAGE plpgsql
            """
        )
        for table_name in (
            "evidence_source_versions",
            "source_pages",
            "source_chunks",
            "source_chunk_relations",
            "attachment_processing_attempts",
            "search_index_job_attempts",
            "attachment_safety_findings",
            "attachment_quarantine_reviews",
            "evidence_relations",
            "draft_citations",
        ):
            _create_append_only_trigger(table_name)
        op.execute(
            """
            CREATE OR REPLACE FUNCTION reject_evidence_content_mutation() RETURNS trigger AS $$
            BEGIN
              IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'evidence item content is immutable';
              END IF;
              IF NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
                 OR NEW.case_id IS DISTINCT FROM OLD.case_id
                 OR NEW.source_id IS DISTINCT FROM OLD.source_id
                 OR NEW.source_version_id IS DISTINCT FROM OLD.source_version_id
                 OR NEW.statement IS DISTINCT FROM OLD.statement
                 OR NEW.claim_type IS DISTINCT FROM OLD.claim_type
                 OR NEW.verification_status IS DISTINCT FROM OLD.verification_status
                 OR NEW.extraction_quality IS DISTINCT FROM OLD.extraction_quality
                 OR NEW.materiality IS DISTINCT FROM OLD.materiality
                 OR NEW.locator IS DISTINCT FROM OLD.locator
                 OR NEW.valid_from IS DISTINCT FROM OLD.valid_from
                 OR NEW.valid_to IS DISTINCT FROM OLD.valid_to
                 OR NEW.created_by_type IS DISTINCT FROM OLD.created_by_type
                 OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
                 OR NEW.content_hash IS DISTINCT FROM OLD.content_hash
                 OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION 'evidence item content is immutable';
              END IF;
              RETURN NEW;
            END;
            $$ LANGUAGE plpgsql
            """
        )
        op.execute(
            """
            CREATE TRIGGER evidence_items_content_immutable
              BEFORE UPDATE OR DELETE ON evidence_items
              FOR EACH ROW EXECUTE FUNCTION reject_evidence_content_mutation();
            """
        )

    checksum = hashlib.sha256(b"greenfield:no-legacy-attachment-data:v1").hexdigest()
    op.execute(
        sa.text(
            "INSERT INTO migration_runs (migration_run_id, migration_key, input_checksum, record_counts) "
            "VALUES (:id, :key, :checksum, CAST(:counts AS json))"
        ).bindparams(
            id=NativeUUID("00000000-0000-0000-0000-000000000008"),
            key=revision,
            checksum=checksum,
            counts='{"legacy_attachments": 0, "legacy_sources": 0}',
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    data_tables = (
        "case_attachments",
        "evidence_sources",
        "evidence_source_versions",
        "source_pages",
        "source_chunks",
        "source_chunk_relations",
        "attachment_processing_jobs",
        "attachment_processing_attempts",
        "attachment_safety_findings",
        "attachment_quarantine_reviews",
        "search_index_jobs",
        "search_index_job_attempts",
        "source_index_manifests",
        "evidence_items",
        "evidence_relations",
        "draft_citations",
    )
    if any(bind.exec_driver_sql(f"SELECT EXISTS (SELECT 1 FROM {table_name})").scalar() for table_name in data_tables):
        raise RuntimeError("Refusing downgrade: attachment, index, or Evidence data exists")

    if bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS evidence_items_content_immutable ON evidence_items")
        op.execute("DROP FUNCTION IF EXISTS reject_evidence_content_mutation()")
        for table_name in (
            "evidence_source_versions",
            "source_pages",
            "source_chunks",
            "source_chunk_relations",
            "attachment_processing_attempts",
            "search_index_job_attempts",
            "attachment_safety_findings",
            "attachment_quarantine_reviews",
            "evidence_relations",
            "draft_citations",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {table_name}_immutable ON {table_name}")
        op.execute("DROP FUNCTION IF EXISTS reject_attachment_ledger_mutation()")

    op.drop_constraint(
        "fk_evidence_sources_current_version", "evidence_sources", type_="foreignkey"
    )
    drop_order = (
        "draft_citations",
        "evidence_relations",
        "evidence_items",
        "source_index_manifests",
        "search_index_job_attempts",
        "search_index_jobs",
        "attachment_quarantine_reviews",
        "attachment_safety_findings",
        "attachment_processing_attempts",
        "attachment_processing_jobs",
        "source_chunk_relations",
        "source_chunks",
        "source_pages",
        "case_attachments",
        "evidence_source_versions",
        "evidence_sources",
    )
    for table_name in drop_order:
        op.drop_table(table_name)
    op.drop_table("migration_runs")
    op.drop_constraint("uq_cases_tenant_case", "cases", type_="unique")
