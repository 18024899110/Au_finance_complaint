import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine


@pytest.mark.asyncio
async def test_postgres_official_snapshot_lifecycle_projection_is_append_only() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL migration integration tests")
    engine = create_async_engine(database_url)
    source_id, snapshot_id = uuid4(), uuid4()
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                tables = set(
                    (
                        await connection.scalars(
                            text(
                                "SELECT table_name FROM information_schema.tables "
                                "WHERE table_name IN ('official_snapshot_lifecycle_states', "
                                "'official_snapshot_lifecycle_events')"
                            )
                        )
                    ).all()
                )
                assert tables == {
                    "official_snapshot_lifecycle_states",
                    "official_snapshot_lifecycle_events",
                }
                await connection.execute(
                    text(
                        "INSERT INTO official_source_allowlists "
                        "(source_id, authority, jurisdiction, lifecycle_status, version) "
                        "VALUES (:source_id, 'ASIC', 'AU', 'active', 1)"
                    ),
                    {"source_id": source_id},
                )
                await connection.execute(
                    text(
                        "INSERT INTO official_snapshots "
                        "(snapshot_id, source_id, source_version_id, authority, jurisdiction, "
                        "snapshot_version, effective_from, sanitized_object_ref, approval_status, "
                        "activation_status, content_hash) "
                        "VALUES (:snapshot_id, :source_id, :source_version_id, 'ASIC', 'AU', 1, "
                        "CURRENT_DATE, 'sanitized/test.pdf', 'not_submitted', 'pending_review', :hash)"
                    ),
                    {
                        "snapshot_id": snapshot_id,
                        "source_id": source_id,
                        "source_version_id": uuid4(),
                        "hash": "a" * 64,
                    },
                )
                await connection.execute(
                    text(
                        "INSERT INTO official_snapshot_lifecycle_states "
                        "(snapshot_id, source_id, source_version_id, approval_status, activation_status, version) "
                        "SELECT snapshot_id, source_id, source_version_id, 'not_submitted', 'pending_review', 1 "
                        "FROM official_snapshots WHERE snapshot_id = :snapshot_id"
                    ),
                    {"snapshot_id": snapshot_id},
                )
                await connection.execute(
                    text(
                        "INSERT INTO official_snapshot_lifecycle_events "
                        "(event_id, snapshot_id, event_number, event_type, approval_status, "
                        "activation_status, reason_code) "
                        "VALUES (:event_id, :snapshot_id, 1, 'safe_processing_completed', "
                        "'not_submitted', 'pending_review', 'test')"
                    ),
                    {"event_id": uuid4(), "snapshot_id": snapshot_id},
                )
                with pytest.raises(DBAPIError):
                    async with connection.begin_nested():
                        await connection.execute(
                            text(
                                "UPDATE official_snapshot_lifecycle_events "
                                "SET reason_code = 'mutated' WHERE snapshot_id = :snapshot_id"
                            ),
                            {"snapshot_id": snapshot_id},
                        )
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()
