import os
from importlib import import_module
from inspect import getsource
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine


def test_attachment_evidence_migration_declares_the_greenfield_revision() -> None:
    migration = import_module("apps.api.alembic.versions.0008_attachment_evidence")

    assert migration.revision == "0008_attachment_evidence"
    assert migration.down_revision == "0007_global_config_unique"


def test_migration_defines_page_level_ocr_quality_without_block_confidence() -> None:
    migration = import_module("apps.api.alembic.versions.0008_attachment_evidence")

    source = getsource(migration)
    assert "source_pages" in source
    assert "low_confidence_ocr" in source
    assert 'sa.Column("block_confidence"' not in source


def test_processing_job_status_migration_declares_closed_states() -> None:
    migration = import_module("apps.api.alembic.versions.0010_attachment_processing_job_status")

    assert migration.revision == "0010_processing_job_status"
    assert "ck_processing_jobs_status" in getsource(migration)


@pytest.mark.asyncio
async def test_postgres_enforces_attachment_and_index_integrity() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL migration integration tests")

    engine = create_async_engine(database_url)
    tenant_id = uuid4()
    case_id = uuid4()
    source_id = uuid4()
    source_version_id = uuid4()
    other_tenant_id = uuid4()
    other_case_id = uuid4()
    other_source_id = uuid4()
    other_source_version_id = uuid4()
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                await connection.execute(
                    text(
                        "INSERT INTO tenants (tenant_id, status, created_at) "
                        "VALUES (:id, 'active', CURRENT_TIMESTAMP)"
                    ),
                    {"id": tenant_id},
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
                        "INSERT INTO tenants (tenant_id, status, created_at) "
                        "VALUES (:id, 'active', CURRENT_TIMESTAMP)"
                    ),
                    {"id": other_tenant_id},
                )
                await connection.execute(
                    text(
                        "INSERT INTO cases (case_id, tenant_id, technical_state, version, "
                        "created_at, updated_at) VALUES (:case_id, :tenant_id, 'active', 1, "
                        "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"case_id": other_case_id, "tenant_id": other_tenant_id},
                )
                await _insert_source(
                    connection, tenant_id=tenant_id, case_id=case_id, source_id=source_id
                )
                await _insert_source_version(
                    connection,
                    tenant_id=tenant_id,
                    source_id=source_id,
                    source_version_id=source_version_id,
                )
                await _insert_source(
                    connection,
                    tenant_id=other_tenant_id,
                    case_id=other_case_id,
                    source_id=other_source_id,
                )
                await _insert_source_version(
                    connection,
                    tenant_id=other_tenant_id,
                    source_id=other_source_id,
                    source_version_id=other_source_version_id,
                )
                attachment_id = await _insert_attachment(
                    connection,
                    tenant_id=tenant_id,
                    case_id=case_id,
                    source_id=source_id,
                    source_version_id=source_version_id,
                )
                await _insert_search_job(
                    connection,
                    tenant_id=tenant_id,
                    source_id=source_id,
                    source_version_id=source_version_id,
                    idempotency_key="a" * 64,
                )
                with pytest.raises(IntegrityError):
                    async with connection.begin_nested():
                        await _insert_search_job(
                            connection,
                            tenant_id=tenant_id,
                            source_id=source_id,
                            source_version_id=source_version_id,
                            idempotency_key="a" * 64,
                        )
                with pytest.raises(IntegrityError):
                    async with connection.begin_nested():
                        await _insert_attachment(
                            connection,
                            tenant_id=tenant_id,
                            case_id=case_id,
                            source_id=source_id,
                            source_version_id=other_source_version_id,
                        )
                with pytest.raises(IntegrityError):
                    async with connection.begin_nested():
                        await connection.execute(
                            text(
                                "INSERT INTO attachment_processing_jobs (processing_job_id, tenant_id, "
                                "case_id, attachment_id, source_id, source_version_id, current_stage, "
                                "status, cancel_requested, attempts, version) VALUES (:job_id, :tenant_id, "
                                ":case_id, :attachment_id, :source_id, :source_version_id, 'malware_scan', "
                                "'invalid', false, 0, 1)"
                            ),
                            {
                                "job_id": uuid4(),
                                "tenant_id": tenant_id,
                                "case_id": case_id,
                                "attachment_id": attachment_id,
                                "source_id": source_id,
                                "source_version_id": source_version_id,
                            },
                        )
                columns = await connection.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'source_pages'"
                    )
                )
                assert "quality" in set(columns.scalars())
                assert "block_confidence" not in set(columns.scalars())
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


async def _insert_source(
    connection: AsyncConnection,
    *,
    tenant_id: UUID,
    case_id: UUID,
    source_id: UUID,
) -> None:
    await connection.execute(
        text(
            "INSERT INTO evidence_sources (source_id, tenant_id, case_id, source_kind, source_role, "
            "created_by_type, version) VALUES (:source_id, :tenant_id, :case_id, 'attachment', "
            "'attachment', 'system', 1)"
        ),
        {"source_id": source_id, "tenant_id": tenant_id, "case_id": case_id},
    )


async def _insert_source_version(
    connection: AsyncConnection,
    *,
    tenant_id: UUID,
    source_id: UUID,
    source_version_id: UUID,
) -> None:
    await connection.execute(
        text(
            "INSERT INTO evidence_source_versions (source_version_id, source_id, tenant_id, "
            "version_number, processing_status) VALUES (:source_version_id, :source_id, :tenant_id, "
            "1, 'uploaded')"
        ),
        {
            "source_version_id": source_version_id,
            "source_id": source_id,
            "tenant_id": tenant_id,
        },
    )


async def _insert_attachment(
    connection: AsyncConnection,
    *,
    tenant_id: UUID,
    case_id: UUID,
    source_id: UUID,
    source_version_id: UUID,
) -> UUID:
    attachment_id = uuid4()
    await connection.execute(
        text(
            "INSERT INTO case_attachments (attachment_id, tenant_id, case_id, source_id, "
            "current_source_version_id, processing_status, lifecycle_status, client_request_id, "
            "version) VALUES (:attachment_id, :tenant_id, :case_id, :source_id, "
            ":source_version_id, 'uploaded', 'active', :client_request_id, 1)"
        ),
        {
            "attachment_id": attachment_id,
            "tenant_id": tenant_id,
            "case_id": case_id,
            "source_id": source_id,
            "source_version_id": source_version_id,
            "client_request_id": str(uuid4()),
        },
    )
    return attachment_id


async def _insert_search_job(
    connection: AsyncConnection,
    *,
    tenant_id: UUID,
    source_id: UUID,
    source_version_id: UUID,
    idempotency_key: str,
) -> None:
    await connection.execute(
        text(
            "INSERT INTO search_index_jobs (job_id, tenant_id, operation, collection_family, "
            "physical_collection, source_id, source_version_id, expected_content_hash, "
            "embedding_config_version, retrieval_config_version, idempotency_key, status, version) "
            "VALUES (:job_id, :tenant_id, 'reconcile_source', 'case_attachment_chunks', 'test_v1', "
            ":source_id, :source_version_id, :content_hash, 'test-embedding', 'test-retrieval', "
            ":idempotency_key, 'pending', 1)"
        ),
        {
            "job_id": uuid4(),
            "tenant_id": tenant_id,
            "source_id": source_id,
            "source_version_id": source_version_id,
            "content_hash": "b" * 64,
            "idempotency_key": idempotency_key,
        },
    )
