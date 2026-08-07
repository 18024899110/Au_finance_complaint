from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests._support import require_safe_test_database_url

pytestmark = [pytest.mark.integration, pytest.mark.postgres]

API_ROOT = Path(__file__).resolve().parents[2]
TENANT_ID = UUID("00000000-0000-0000-0000-000000000001")
USER_IDS = {
    "operator": UUID("00000000-0000-0000-0000-000000000101"),
    "reviewer": UUID("00000000-0000-0000-0000-000000000102"),
    "admin": UUID("00000000-0000-0000-0000-000000000103"),
    "compliance": UUID("00000000-0000-0000-0000-000000000104"),
    "unknown": UUID("00000000-0000-0000-0000-000000000105"),
}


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


async def _execute(sql: str, **parameters: object) -> list[dict[str, object]]:
    engine: AsyncEngine = create_async_engine(_database_url())
    try:
        async with engine.begin() as connection:
            result = await connection.execute(text(sql), parameters)
            if not result.returns_rows:
                return []
            return [dict(row) for row in result.mappings().all()]
    finally:
        await engine.dispose()


def _reset_database() -> None:
    _run_alembic("downgrade", "base", check=False)
    _run_alembic("upgrade", "0001")


async def _seed_legacy_users() -> None:
    await _execute(
        """
        INSERT INTO tenants (tenant_id, name)
        VALUES (:tenant_id, 'Migration Test Tenant')
        ON CONFLICT (tenant_id) DO NOTHING
        """,
        tenant_id=TENANT_ID,
    )
    for role, user_id in USER_IDS.items():
        legacy_role = {
            "unknown": "viewer",
            "compliance": "compliance_lead",
        }.get(role, role)
        await _execute(
            """
            INSERT INTO users (user_id, tenant_id, email, full_name, role)
            VALUES (:user_id, :tenant_id, :email, :full_name, CAST(:role AS user_role_enum))
            """,
            user_id=user_id,
            tenant_id=TENANT_ID,
            email=f"{role}@migration.test",
            full_name=role,
            role=legacy_role,
        )


@pytest.fixture
def prepared_database() -> None:
    _reset_database()
    asyncio.run(_execute("ALTER TYPE user_role_enum ADD VALUE IF NOT EXISTS 'viewer'"))
    asyncio.run(_seed_legacy_users())
    yield
    _run_alembic("downgrade", "base", check=False)


def test_upgrade_backfills_scoped_memberships_and_records_unknown_role(prepared_database: None) -> None:
    _run_alembic("upgrade", "0002")

    memberships = asyncio.run(
        _execute(
            "SELECT user_id, status FROM tenant_memberships ORDER BY user_id"
        )
    )
    assert len(memberships) == len(USER_IDS)

    assignments = asyncio.run(
        _execute("SELECT role FROM membership_role_assignments ORDER BY role")
    )
    assert [row["role"] for row in assignments] == [
        "case_handler",
        "compliance_reviewer",
        "compliance_reviewer",
        "system_administrator",
    ]

    admin_grants = asyncio.run(
        _execute(
            """
            SELECT count(*) AS count
            FROM permission_grants pg
            JOIN tenant_memberships tm ON tm.membership_id = pg.membership_id
            WHERE tm.user_id = :user_id
            """,
            user_id=USER_IDS["admin"],
        )
    )
    assert admin_grants[0]["count"] == 0

    exceptions = asyncio.run(
        _execute(
            """
            SELECT details->'unknown_roles' AS unknown_roles
            FROM migration_runs
            WHERE revision = '0002'
            ORDER BY created_at DESC
            LIMIT 1
            """
        )
    )
    assert exceptions[0]["unknown_roles"] == ["viewer"]

    columns = asyncio.run(
        _execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'users' AND column_name IN ('legacy_tenant_id', 'legacy_role')
            ORDER BY column_name
            """
        )
    )
    assert [row["column_name"] for row in columns] == ["legacy_role", "legacy_tenant_id"]


def test_backfill_helper_is_idempotent(prepared_database: None) -> None:
    _run_alembic("upgrade", "0002")
    first = asyncio.run(
        _execute(
            "SELECT input_count, output_count, checksum FROM migration_runs WHERE revision = '0002'"
        )
    )

    _run_alembic("upgrade", "0002")
    second = asyncio.run(
        _execute(
            "SELECT input_count, output_count, checksum FROM migration_runs WHERE revision = '0002'"
        )
    )
    assert second == first


def test_approval_requester_cannot_decide_their_own_request(prepared_database: None) -> None:
    _run_alembic("upgrade", "0002")
    request_id = uuid4()
    asyncio.run(
        _execute(
            """
            INSERT INTO approval_requests
            (request_id, tenant_id, purpose, target_type, target_id, target_version, target_hash, proposed_by, expires_at)
            VALUES
            (:request_id, :tenant_id, 'kill_switch_restore', 'kill_switch', :target_id, 1, 'hash', :proposed_by, now() + interval '1 hour')
            """,
            request_id=request_id,
            tenant_id=TENANT_ID,
            target_id=uuid4(),
            proposed_by=USER_IDS["admin"],
        )
    )

    with pytest.raises(Exception, match="own request"):
        asyncio.run(
            _execute(
                """
                INSERT INTO approval_decisions (request_id, actor_id, decision, reason)
                VALUES (:request_id, :actor_id, 'approved', 'self approval must be rejected')
                """,
                request_id=request_id,
                actor_id=USER_IDS["admin"],
            )
        )

    asyncio.run(_execute("DELETE FROM approval_requests WHERE request_id = :request_id", request_id=request_id))


def test_downgrade_refuses_after_new_audit_or_approval_data(prepared_database: None) -> None:
    _run_alembic("upgrade", "0002")
    asyncio.run(
        _execute(
            """
            INSERT INTO audit_logs (tenant_id, actor_type, actor_roles, action, object_type, object_id)
            VALUES (:tenant_id, 'human', '[]'::jsonb, 'test.event', 'test', 'one')
            """,
            tenant_id=TENANT_ID,
        )
    )

    result = _run_alembic("downgrade", "0001", check=False)
    assert result.returncode != 0
    assert "refuse" in (result.stdout + result.stderr).lower()
