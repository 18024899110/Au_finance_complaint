from __future__ import annotations

import os
from importlib import import_module
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine


def test_official_conditional_validator_migration_uses_a_postgres_safe_revision_id() -> None:
    migration = import_module("apps.api.alembic.versions.0026_official_validators")

    assert migration.revision == "0026_official_validators"
    assert len(migration.revision) <= 32
    assert migration.down_revision == "0025_sync_job_active_unique"


@pytest.mark.asyncio
async def test_postgres_conditional_validator_requires_a_complete_opaque_etag() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL migration integration tests")
    engine = create_async_engine(database_url)
    source_id = uuid4()
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                await connection.execute(
                    text(
                        "INSERT INTO official_source_allowlists "
                        "(source_id, authority, jurisdiction, lifecycle_status, version) "
                        "VALUES (:source_id, 'ASIC', 'AU', 'active', 1)"
                    ),
                    {"source_id": source_id},
                )
                with pytest.raises(DBAPIError):
                    async with connection.begin_nested():
                        await connection.execute(
                            text(
                                "INSERT INTO official_source_conditional_validators "
                                "(validator_id, source_id, source_config_version, etag_ciphertext, "
                                "etag_key_ref, etag_fingerprint, version, updated_at) "
                                "VALUES (:validator_id, :source_id, 'v1', 'opaque', NULL, "
                                "'f'::text, 1, CURRENT_TIMESTAMP)"
                            ),
                            {"validator_id": uuid4(), "source_id": source_id},
                        )
                await connection.execute(
                    text(
                        "INSERT INTO official_source_conditional_validators "
                        "(validator_id, source_id, source_config_version, etag_ciphertext, "
                        "etag_key_ref, etag_fingerprint, version, updated_at) "
                        "VALUES (:validator_id, :source_id, 'v1', 'opaque', 'worker-key-v1', "
                        ":fingerprint, 1, CURRENT_TIMESTAMP)"
                    ),
                    {"validator_id": uuid4(), "source_id": source_id, "fingerprint": "f" * 64},
                )
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()
