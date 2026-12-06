import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


@pytest.mark.asyncio
async def test_postgres_source_pages_and_chunks_support_non_case_sources() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL migration tests")
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            nullable_rows = (
                await connection.execute(
                    text(
                        "SELECT c.relname, a.attnotnull "
                        "FROM pg_attribute a "
                        "JOIN pg_class c ON c.oid = a.attrelid "
                        "WHERE c.relname IN ('source_pages', 'source_chunks') "
                        "AND a.attname = 'case_id' ORDER BY c.relname"
                    )
                )
            ).all()
            constraints = (
                await connection.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid IN ('source_pages'::regclass, 'source_chunks'::regclass) "
                        "AND contype = 'f' ORDER BY conname"
                    )
                )
            ).scalars().all()
    finally:
        await engine.dispose()

    assert nullable_rows == [("source_chunks", False), ("source_pages", False)]
    assert "fk_source_pages_scope_source" in constraints
    assert "fk_source_pages_scope_source_version" in constraints
    assert "fk_source_chunks_scope_source" in constraints
    assert "fk_source_chunks_scope_source_version" in constraints
    assert "fk_source_pages_tenant_case_source" not in constraints
    assert "fk_source_chunks_tenant_case_source" not in constraints
    assert "fk_source_pages_tenant_source" not in constraints
    assert "fk_source_chunks_tenant_source" not in constraints
