"""Separate platform official knowledge from tenant-owned knowledge.

Revision ID: 0022_platform_scope
Revises: 0021_policy_retrieval_merge

This is forward-only for rows using platform scope. Downgrade refuses to discard
those rows; a future production rollout requires its own approved migration plan.
"""

import sqlalchemy as sa
from alembic import op

revision = "0022_platform_scope"
down_revision = "0021_policy_retrieval_merge"
branch_labels = None
depends_on = None

_SCOPE_TABLES = (
    "evidence_sources",
    "evidence_source_versions",
    "source_pages",
    "source_chunks",
    "source_chunk_relations",
    "search_index_jobs",
    "search_index_verifications",
    "source_index_manifests",
    "outbox_events",
)


def _scope_check(*, case_column: str | None = None, source: bool = False) -> str:
    platform_extra = f" AND {case_column} IS NULL" if case_column else ""
    if source:
        platform_extra += " AND source_kind = 'official_regulator'"
    return (
        "(scope_kind = 'tenant' AND tenant_id IS NOT NULL) OR "
        f"(scope_kind = 'platform' AND tenant_id IS NULL{platform_extra})"
    )


def upgrade() -> None:
    for table_name in _SCOPE_TABLES:
        op.add_column(
            table_name,
            sa.Column("scope_kind", sa.String(16), nullable=False, server_default="tenant"),
        )
        op.alter_column(table_name, "tenant_id", existing_type=sa.Uuid(), nullable=True)

    for table_name, check_name, expression in (
        ("evidence_sources", "ck_evidence_sources_scope", _scope_check(case_column="case_id", source=True)),
        ("evidence_source_versions", "ck_source_versions_scope", _scope_check()),
        ("source_pages", "ck_source_pages_scope", _scope_check(case_column="case_id")),
        ("source_chunks", "ck_source_chunks_scope", _scope_check(case_column="case_id")),
        ("source_chunk_relations", "ck_chunk_relations_scope", _scope_check()),
        ("search_index_jobs", "ck_search_jobs_scope", _scope_check()),
        ("search_index_verifications", "ck_index_verifications_scope", _scope_check()),
        ("source_index_manifests", "ck_source_manifests_scope", _scope_check()),
        ("outbox_events", "ck_outbox_events_scope", _scope_check()),
    ):
        op.create_check_constraint(check_name, table_name, expression)

    op.create_check_constraint(
        "ck_search_jobs_scope_collection",
        "search_index_jobs",
        "(scope_kind = 'platform' AND collection_family = 'official_policy_chunks') OR "
        "(scope_kind = 'tenant' AND collection_family <> 'official_policy_chunks')",
    )
    op.create_check_constraint(
        "ck_source_manifests_scope_collection",
        "source_index_manifests",
        "(scope_kind = 'platform' AND collection_family = 'official_policy_chunks') OR "
        "(scope_kind = 'tenant' AND collection_family <> 'official_policy_chunks')",
    )

    op.drop_constraint("fk_evidence_sources_current_version", "evidence_sources", type_="foreignkey")
    op.drop_constraint("fk_source_versions_tenant_source", "evidence_source_versions", type_="foreignkey")
    op.drop_constraint("fk_source_versions_supersedes", "evidence_source_versions", type_="foreignkey")
    op.drop_constraint("fk_source_pages_tenant_source", "source_pages", type_="foreignkey")
    op.drop_constraint("fk_source_pages_source_version", "source_pages", type_="foreignkey")
    op.drop_constraint("fk_source_chunks_tenant_source", "source_chunks", type_="foreignkey")
    op.drop_constraint("fk_source_chunks_source_version", "source_chunks", type_="foreignkey")
    op.drop_constraint("fk_source_chunks_parent_same_version", "source_chunks", type_="foreignkey")
    op.drop_constraint("fk_chunk_relations_from_same_version", "source_chunk_relations", type_="foreignkey")
    op.drop_constraint("fk_chunk_relations_to_same_version", "source_chunk_relations", type_="foreignkey")
    op.drop_constraint("fk_search_jobs_source_version", "search_index_jobs", type_="foreignkey")
    op.drop_constraint("fk_search_jobs_chunk", "search_index_jobs", type_="foreignkey")
    op.drop_constraint("fk_source_manifest_source_version", "source_index_manifests", type_="foreignkey")

    op.create_unique_constraint(
        "uq_evidence_sources_scope_source", "evidence_sources", ["scope_kind", "source_id"]
    )
    op.create_unique_constraint(
        "uq_source_versions_scope_source_version",
        "evidence_source_versions",
        ["scope_kind", "source_id", "source_version_id"],
    )
    op.create_unique_constraint(
        "uq_source_chunks_scope_version_chunk",
        "source_chunks",
        ["scope_kind", "source_version_id", "chunk_id"],
    )

    op.create_foreign_key(
        "fk_source_versions_scope_source",
        "evidence_source_versions",
        "evidence_sources",
        ["scope_kind", "source_id"],
        ["scope_kind", "source_id"],
    )
    op.create_foreign_key(
        "fk_source_versions_scope_supersedes",
        "evidence_source_versions",
        "evidence_source_versions",
        ["scope_kind", "source_id", "supersedes_source_version_id"],
        ["scope_kind", "source_id", "source_version_id"],
    )
    op.create_foreign_key(
        "fk_evidence_sources_current_scope_version",
        "evidence_sources",
        "evidence_source_versions",
        ["scope_kind", "source_id", "current_source_version_id"],
        ["scope_kind", "source_id", "source_version_id"],
    )
    for table_name in ("source_pages", "source_chunks"):
        op.create_foreign_key(
            f"fk_{table_name}_scope_source",
            table_name,
            "evidence_sources",
            ["scope_kind", "source_id"],
            ["scope_kind", "source_id"],
        )
        op.create_foreign_key(
            f"fk_{table_name}_scope_source_version",
            table_name,
            "evidence_source_versions",
            ["scope_kind", "source_id", "source_version_id"],
            ["scope_kind", "source_id", "source_version_id"],
        )
    op.create_foreign_key(
        "fk_source_chunks_scope_parent",
        "source_chunks",
        "source_chunks",
        ["scope_kind", "source_version_id", "parent_chunk_id"],
        ["scope_kind", "source_version_id", "chunk_id"],
    )
    for endpoint in ("from", "to"):
        op.create_foreign_key(
            f"fk_chunk_relations_{endpoint}_scope_version",
            "source_chunk_relations",
            "source_chunks",
            ["scope_kind", "source_version_id", f"{endpoint}_chunk_id"],
            ["scope_kind", "source_version_id", "chunk_id"],
        )
    for table_name, constraint_name in (
        ("search_index_jobs", "fk_search_jobs_scope_source_version"),
        ("source_index_manifests", "fk_source_manifest_scope_source_version"),
    ):
        op.create_foreign_key(
            constraint_name,
            table_name,
            "evidence_source_versions",
            ["scope_kind", "source_id", "source_version_id"],
            ["scope_kind", "source_id", "source_version_id"],
        )
    op.create_foreign_key(
        "fk_search_jobs_scope_chunk",
        "search_index_jobs",
        "source_chunks",
        ["scope_kind", "source_version_id", "chunk_id"],
        ["scope_kind", "source_version_id", "chunk_id"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table_name in _SCOPE_TABLES:
        has_platform_rows = bind.execute(
            sa.text(f"SELECT EXISTS (SELECT 1 FROM {table_name} WHERE scope_kind = 'platform')")
        ).scalar()
        if has_platform_rows:
            raise RuntimeError(f"Refusing downgrade: {table_name} contains platform knowledge rows")
    raise RuntimeError("Forward-only migration: remove platform scope only through an approved migration")
