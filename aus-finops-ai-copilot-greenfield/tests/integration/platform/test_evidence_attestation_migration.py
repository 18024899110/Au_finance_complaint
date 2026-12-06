import os
from importlib import import_module
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine


def test_evidence_attestation_migration_uses_a_postgres_safe_revision_id() -> None:
    migration = import_module("apps.api.alembic.versions.0014_evidence_conflict_attestation")

    assert migration.revision == "0014_evidence_attest"
    assert len(migration.revision) <= 32
    assert migration.down_revision == "0013_evidence_events"


@pytest.mark.asyncio
async def test_postgres_rejects_evidence_and_attestation_hard_deletes() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL migration integration tests")
    engine = create_async_engine(database_url)
    tenant_id, case_id = uuid4(), uuid4()
    source_id, source_version_id = uuid4(), uuid4()
    first_evidence_id, second_evidence_id = uuid4(), uuid4()
    receipt_id, attestation_id = uuid4(), uuid4()
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                constraint_names = set(
                    (
                        await connection.scalars(
                            text(
                                "SELECT conname FROM pg_constraint WHERE conname IN "
                                "('uq_evidence_sources_case_source', "
                                "'uq_source_versions_tenant_source_version', "
                                "'uq_evidence_items_tenant_case', "
                                "'uq_human_attestation_reviewer_target')"
                            )
                        )
                    ).all()
                )
                assert constraint_names == {
                    "uq_evidence_sources_case_source",
                    "uq_source_versions_tenant_source_version",
                    "uq_evidence_items_tenant_case",
                    "uq_human_attestation_reviewer_target",
                }
                await connection.execute(
                    text(
                        "INSERT INTO tenants (tenant_id, status, created_at) "
                        "VALUES (:tenant_id, 'active', CURRENT_TIMESTAMP)"
                    ),
                    {"tenant_id": tenant_id},
                )
                await connection.execute(
                    text(
                        "INSERT INTO cases (case_id, tenant_id, technical_state, version, "
                        "created_at, updated_at) VALUES (:case_id, :tenant_id, 'active', 1, "
                        "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"case_id": case_id, "tenant_id": tenant_id},
                )
                await connection.execute(
                    text(
                        "INSERT INTO evidence_sources (source_id, tenant_id, case_id, source_kind, "
                        "source_role, created_by_type, version) VALUES (:source_id, :tenant_id, "
                        ":case_id, 'attachment', 'attachment', 'system', 1)"
                    ),
                    {"source_id": source_id, "tenant_id": tenant_id, "case_id": case_id},
                )
                await connection.execute(
                    text(
                        "INSERT INTO evidence_source_versions (source_version_id, source_id, tenant_id, "
                        "version_number, processing_status, extraction_quality) VALUES "
                        "(:source_version_id, :source_id, :tenant_id, 1, 'ready', 'normal')"
                    ),
                    {
                        "source_version_id": source_version_id,
                        "source_id": source_id,
                        "tenant_id": tenant_id,
                    },
                )
                for evidence_id in (first_evidence_id, second_evidence_id):
                    await connection.execute(
                        text(
                            "INSERT INTO evidence_items (evidence_id, tenant_id, case_id, source_id, "
                            "source_version_id, statement, claim_type, verification_status, "
                            "extraction_quality, materiality, lifecycle_status, locator, "
                            "created_by_type, content_hash, version, created_at, updated_at) VALUES "
                            "(:evidence_id, :tenant_id, :case_id, :source_id, :source_version_id, "
                            "'test statement', 'assertion', 'disputed', 'normal', 'high', 'active', "
                            "CAST('{}' AS json), 'system', :content_hash, 1, CURRENT_TIMESTAMP, "
                            "CURRENT_TIMESTAMP)"
                        ),
                        {
                            "evidence_id": evidence_id,
                            "tenant_id": tenant_id,
                            "case_id": case_id,
                            "source_id": source_id,
                            "source_version_id": source_version_id,
                            "content_hash": uuid4().hex * 2,
                        },
                    )
                await connection.execute(
                    text(
                        "INSERT INTO evidence_source_view_receipts (source_view_receipt_id, tenant_id, "
                        "case_id, source_id, source_version_id, viewer_id) VALUES (:receipt_id, "
                        ":tenant_id, :case_id, :source_id, :source_version_id, :viewer_id)"
                    ),
                    {
                        "receipt_id": receipt_id,
                        "tenant_id": tenant_id,
                        "case_id": case_id,
                        "source_id": source_id,
                        "source_version_id": source_version_id,
                        "viewer_id": uuid4(),
                    },
                )
                await connection.execute(
                    text(
                        "INSERT INTO human_attestations (attestation_id, tenant_id, case_id, "
                        "target_evidence_id, attestation_evidence_id, source_view_receipt_id, attester_id, "
                        "external_system_category, external_reference, signed_statement, signed_reason) "
                        "VALUES (:attestation_id, :tenant_id, :case_id, :target_evidence_id, "
                        ":attestation_evidence_id, :receipt_id, :attester_id, 'payment_platform', "
                        "'reference', 'signed statement', 'signed reason')"
                    ),
                    {
                        "attestation_id": attestation_id,
                        "tenant_id": tenant_id,
                        "case_id": case_id,
                        "target_evidence_id": first_evidence_id,
                        "attestation_evidence_id": second_evidence_id,
                        "receipt_id": receipt_id,
                        "attester_id": uuid4(),
                    },
                )
                with pytest.raises(DBAPIError):
                    async with connection.begin_nested():
                        await connection.execute(
                            text("DELETE FROM evidence_items WHERE evidence_id = :evidence_id"),
                            {"evidence_id": first_evidence_id},
                        )
                with pytest.raises(DBAPIError):
                    async with connection.begin_nested():
                        await connection.execute(
                            text(
                                "UPDATE human_attestations SET external_reference = 'changed' "
                                "WHERE attestation_id = :attestation_id"
                            ),
                            {"attestation_id": attestation_id},
                        )
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()
