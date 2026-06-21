"""Initial schema — all tables for Phase 2

Revision ID: 0001
Revises:
Create Date: 2026-03-27

Creates:
  tenants, users, cases, case_events,
  documents, document_versions, case_attachments,
  chunks (with pgvector embedding column + HNSW index),
  retrieval_logs, workflow_runs, workflow_steps,
  citations, review_tasks, audit_logs
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers
revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None

EMBEDDING_DIM = 1536  # text-embedding-3-small


def upgrade() -> None:
    # ── Extensions (must exist before table creation) ─────────────────────────
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS \"uuid-ossp\"")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # ── Custom enum types ─────────────────────────────────────────────────────
    user_role_enum = postgresql.ENUM(
        "operator", "reviewer", "admin", "compliance_lead",
        name="user_role_enum", create_type=True
    )
    complaint_channel_enum = postgresql.ENUM(
        "email", "phone", "web_form", "branch", "social_media", "afca", "other",
        name="complaint_channel_enum", create_type=True
    )
    product_area_enum = postgresql.ENUM(
        "home_loan", "personal_loan", "credit_card", "transaction_account",
        "savings_account", "term_deposit", "superannuation", "insurance", "investment", "other",
        name="product_area_enum", create_type=True
    )
    case_status_enum = postgresql.ENUM(
        "open", "in_triage", "awaiting_review", "under_review",
        "escalated", "resolved", "closed",
        name="case_status_enum", create_type=True
    )
    case_priority_enum = postgresql.ENUM(
        "low", "medium", "high", "critical",
        name="case_priority_enum", create_type=True
    )
    for enum in [
        user_role_enum, complaint_channel_enum, product_area_enum,
        case_status_enum, case_priority_enum
    ]:
        enum.create(op.get_bind(), checkfirst=True)

    # ── tenants ───────────────────────────────────────────────────────────────
    op.create_table(
        "tenants",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("name", sa.String(255), nullable=False, unique=True),
        sa.Column("abn", sa.String(11)),
        sa.Column("afsl_number", sa.String(20)),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("config", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # ── users ─────────────────────────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("tenants.tenant_id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("role", postgresql.ENUM(name="user_role_enum", create_type=False), nullable=False, server_default="operator"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("hashed_password", sa.String(255)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])
    op.create_index("ix_users_email", "users", ["email"])

    # ── cases ─────────────────────────────────────────────────────────────────
    op.create_table(
        "cases",
        sa.Column("case_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("complaint_text", sa.Text, nullable=False),
        sa.Column("complaint_channel", postgresql.ENUM(name="complaint_channel_enum", create_type=False), nullable=False),
        sa.Column("product_area", postgresql.ENUM(name="product_area_enum", create_type=False), nullable=False),
        sa.Column("status", postgresql.ENUM(name="case_status_enum", create_type=False), nullable=False,
                  server_default="open"),
        sa.Column("priority", postgresql.ENUM(name="case_priority_enum", create_type=False), nullable=False,
                  server_default="medium"),
        sa.Column("customer_ref", sa.String(100)),
        sa.Column("is_vulnerable_customer", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("is_hardship_related", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("classification_category", sa.String(100)),
        sa.Column("classification_confidence", sa.Numeric(4, 3)),
        sa.Column("risk_score", sa.Numeric(4, 3)),
        sa.Column("risk_flags", postgresql.JSONB),
        sa.Column("review_required", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("assigned_to", postgresql.UUID(as_uuid=True)),
        sa.Column("current_run_id", postgresql.UUID(as_uuid=True)),
        sa.Column("metadata", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_cases_tenant_status", "cases", ["tenant_id", "status"])
    op.create_index("ix_cases_tenant_priority", "cases", ["tenant_id", "priority"])
    op.create_index("ix_cases_tenant_created", "cases", ["tenant_id", "created_at"])

    # ── case_events ───────────────────────────────────────────────────────────
    op.create_table(
        "case_events",
        sa.Column("event_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("case_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True)),
        sa.Column("payload", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_case_events_case_occurred", "case_events", ["case_id", "occurred_at"])

    # ── documents ─────────────────────────────────────────────────────────────
    op.create_table(
        "documents",
        sa.Column("document_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("document_type", sa.String(50), nullable=False),
        sa.Column("product_area", sa.String(100), nullable=False),
        sa.Column("sensitivity", sa.String(20), nullable=False, server_default="internal"),
        sa.Column("ingestion_status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("ingestion_error", sa.Text),
        sa.Column("current_version_id", postgresql.UUID(as_uuid=True)),
        sa.Column("uploaded_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("metadata", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_documents_tenant_type", "documents", ["tenant_id", "document_type"])
    op.create_index("ix_documents_tenant_product", "documents", ["tenant_id", "product_area"])

    # ── document_versions ─────────────────────────────────────────────────────
    op.create_table(
        "document_versions",
        sa.Column("version_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("document_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_number", sa.Integer, nullable=False, server_default="1"),
        sa.Column("storage_path", sa.String(1000), nullable=False),
        sa.Column("original_filename", sa.String(500), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("file_size_bytes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("effective_date", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_document_versions_document", "document_versions", ["document_id"])

    # ── case_attachments ──────────────────────────────────────────────────────
    op.create_table(
        "case_attachments",
        sa.Column("attachment_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("case_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("filename", sa.String(500), nullable=False),
        sa.Column("storage_path", sa.String(1000), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("file_size_bytes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("description", sa.String(1000)),
        sa.Column("uploaded_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_case_attachments_case", "case_attachments", ["case_id"])

    # ── chunks (pgvector) ─────────────────────────────────────────────────────
    op.create_table(
        "chunks",
        sa.Column("chunk_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("document_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("document_versions.version_id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("token_count", sa.Integer, nullable=False, server_default="0"),
        # pgvector column — 1536 dims for text-embedding-3-small
        sa.Column("embedding", sa.Text),     # placeholder; replaced below via raw SQL
        sa.Column("document_title", sa.String(500), nullable=False),
        sa.Column("document_type", sa.String(50), nullable=False),
        sa.Column("product_area", sa.String(100), nullable=False),
        sa.Column("section_title", sa.String(500)),
        sa.Column("section_number", sa.String(50)),
        sa.Column("page_number", sa.Integer),
        sa.Column("sensitivity", sa.String(20), nullable=False, server_default="internal"),
        sa.Column("permission_scope", sa.String(50), nullable=False, server_default="all_roles"),
        sa.Column("superseded", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("metadata", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    # Replace placeholder Text column with real vector type
    op.execute("ALTER TABLE chunks ALTER COLUMN embedding TYPE vector(1536) USING NULL")
    # HNSW index for approximate nearest-neighbour vector search
    op.execute(
        "CREATE INDEX ix_chunks_embedding_hnsw ON chunks "
        "USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    )
    op.create_index("ix_chunks_tenant_type_product", "chunks",
                    ["tenant_id", "document_type", "product_area"])
    op.create_index("ix_chunks_active", "chunks", ["superseded"])
    # GIN index for pg_trgm keyword search on content
    op.execute("CREATE INDEX ix_chunks_content_trgm ON chunks USING gin (content gin_trgm_ops)")

    # ── retrieval_logs ────────────────────────────────────────────────────────
    op.create_table(
        "retrieval_logs",
        sa.Column("log_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("case_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("cases.case_id", ondelete="SET NULL")),
        sa.Column("run_id", postgresql.UUID(as_uuid=True)),
        sa.Column("user_id", postgresql.UUID(as_uuid=True)),
        sa.Column("query", sa.Text, nullable=False),
        sa.Column("document_types_filter", postgresql.ARRAY(sa.String)),
        sa.Column("product_area_filter", sa.String(100)),
        sa.Column("top_k_requested", sa.Integer, nullable=False, server_default="10"),
        sa.Column("returned_chunk_ids", postgresql.ARRAY(postgresql.UUID(as_uuid=True))),
        sa.Column("vector_scores", postgresql.JSONB),
        sa.Column("rerank_scores", postgresql.JSONB),
        sa.Column("latency_ms", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_retrieval_logs_case", "retrieval_logs", ["case_id"])
    op.create_index("ix_retrieval_logs_tenant_created", "retrieval_logs",
                    ["tenant_id", "created_at"])

    # ── workflow_runs ─────────────────────────────────────────────────────────
    op.create_table(
        "workflow_runs",
        sa.Column("run_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("case_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("triggered_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="queued"),
        sa.Column("current_node", sa.String(100)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("risk_flags", postgresql.ARRAY(sa.String)),
        sa.Column("review_required", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("final_status", sa.String(50)),
        sa.Column("error_message", sa.Text),
        sa.Column("langsmith_run_id", sa.String(100)),
        sa.Column("langsmith_trace_url", sa.String(500)),
        sa.Column("state_snapshot", postgresql.JSONB),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_workflow_runs_case", "workflow_runs", ["case_id"])
    op.create_index("ix_workflow_runs_tenant_status", "workflow_runs", ["tenant_id", "status"])

    # ── workflow_steps ────────────────────────────────────────────────────────
    op.create_table(
        "workflow_steps",
        sa.Column("step_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("run_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("workflow_runs.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_order", sa.Integer, nullable=False),
        sa.Column("node_name", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("input_snapshot", postgresql.JSONB),
        sa.Column("output_snapshot", postgresql.JSONB),
        sa.Column("tool_calls", postgresql.JSONB),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Integer),
        sa.Column("error", sa.Text),
    )
    op.create_index("ix_workflow_steps_run_order", "workflow_steps", ["run_id", "step_order"])

    # ── citations ─────────────────────────────────────────────────────────────
    op.create_table(
        "citations",
        sa.Column("citation_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("case_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("workflow_runs.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("draft_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("chunk_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("chunks.chunk_id", ondelete="SET NULL")),
        sa.Column("claim_text", sa.Text, nullable=False),
        sa.Column("source_document_title", sa.String(500), nullable=False),
        sa.Column("source_section", sa.String(500)),
        sa.Column("source_document_type", sa.String(50), nullable=False),
        sa.Column("support_type", sa.String(20), nullable=False, server_default="direct"),
        sa.Column("verified", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("verification_note", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_citations_case_draft", "citations", ["case_id", "draft_id"])
    op.create_index("ix_citations_chunk", "citations", ["chunk_id"])

    # ── review_tasks ──────────────────────────────────────────────────────────
    op.create_table(
        "review_tasks",
        sa.Column("task_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("case_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("workflow_runs.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("risk_flags", postgresql.ARRAY(sa.String)),
        sa.Column("escalation_reason", sa.Text),
        sa.Column("reviewer_id", postgresql.UUID(as_uuid=True)),
        sa.Column("action", sa.String(30)),
        sa.Column("comment", sa.Text),
        sa.Column("edited_draft", sa.Text),
        sa.Column("actioned_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_review_tasks_tenant_status", "review_tasks", ["tenant_id", "status"])
    op.create_index("ix_review_tasks_case", "review_tasks", ["case_id"])

    # ── audit_logs (append-only) ──────────────────────────────────────────────
    op.create_table(
        "audit_logs",
        sa.Column("log_id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True)),
        sa.Column("actor_role", sa.String(50)),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("object_type", sa.String(50), nullable=False),
        sa.Column("object_id", sa.String(100), nullable=False),
        sa.Column("before_summary", postgresql.JSONB),
        sa.Column("after_summary", postgresql.JSONB),
        sa.Column("metadata", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("correlation_id", sa.String(100)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_audit_logs_tenant_occurred", "audit_logs", ["tenant_id", "occurred_at"])
    op.create_index("ix_audit_logs_object", "audit_logs", ["object_type", "object_id"])
    op.create_index("ix_audit_logs_actor", "audit_logs", ["actor_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])


def downgrade() -> None:
    # Drop in reverse dependency order
    op.drop_table("audit_logs")
    op.drop_table("review_tasks")
    op.drop_table("citations")
    op.drop_table("workflow_steps")
    op.drop_table("workflow_runs")
    op.drop_table("retrieval_logs")
    op.drop_table("chunks")
    op.drop_table("case_attachments")
    op.drop_table("document_versions")
    op.drop_table("documents")
    op.drop_table("case_events")
    op.drop_table("cases")
    op.drop_table("users")
    op.drop_table("tenants")

    # Drop custom enum types
    for enum_name in [
        "case_priority_enum", "case_status_enum",
        "product_area_enum", "complaint_channel_enum", "user_role_enum",
    ]:
        op.execute(f"DROP TYPE IF EXISTS {enum_name}")
