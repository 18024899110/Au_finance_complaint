from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests._support import require_safe_test_database_url

pytestmark = [pytest.mark.integration, pytest.mark.postgres]

API_ROOT = Path(__file__).resolve().parents[2]
TENANT_ID = UUID("00000000-0000-0000-0000-000000000001")


def _database_url() -> str:
    raw_url = os.environ.get("TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")
    return require_safe_test_database_url(raw_url)


def _run_alembic(*arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["DATABASE_URL"] = _database_url()
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", *arguments],
        cwd=API_ROOT,
        env=environment,
        check=check,
        capture_output=True,
        text=True,
    )


async def _execute(sql: str, **parameters: object) -> None:
    engine = create_async_engine(_database_url())
    try:
        async with engine.begin() as connection:
            await connection.execute(text(sql), parameters)
    finally:
        await engine.dispose()


@pytest.fixture
def migrated_database() -> None:
    _run_alembic("downgrade", "base", check=False)
    _run_alembic("upgrade", "head")
    yield
    _run_alembic("downgrade", "base", check=False)


def test_audit_logs_reject_update_and_delete(migrated_database: None) -> None:
    log_id = uuid4()
    asyncio.run(
        _execute(
            """
            INSERT INTO audit_logs (log_id, tenant_id, actor_type, actor_roles, action, object_type, object_id)
            VALUES (:log_id, :tenant_id, 'human', '[]'::jsonb, 'test.event', 'test', 'one')
            """,
            log_id=log_id,
            tenant_id=TENANT_ID,
        )
    )

    with pytest.raises(Exception, match="immutable"):
        asyncio.run(
            _execute(
                "UPDATE audit_logs SET action = 'changed' WHERE log_id = :log_id",
                log_id=log_id,
            )
        )
    with pytest.raises(Exception, match="immutable"):
        asyncio.run(
            _execute("DELETE FROM audit_logs WHERE log_id = :log_id", log_id=log_id)
        )
