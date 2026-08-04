"""Strict expected failures that freeze the legacy security migration gaps."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from app.config import Settings
from app.dependencies import _role_rank, get_current_user
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError

from tests._support import require_safe_test_database_url

API_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/copilot",
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/finops",
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/development",
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432",
    ],
)
def test_database_fixture_rejects_non_test_database(database_url: str) -> None:
    with pytest.raises(pytest.UsageError, match=r"\*_test|end with '_test'"):
        require_safe_test_database_url(database_url)


def test_database_fixture_accepts_explicit_test_database() -> None:
    database_url = "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/finops_test"

    assert require_safe_test_database_url(database_url) == database_url


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: rank-based admin inherits Case access",
)
def test_role_hierarchy_allows_admin_case_access_is_a_migration_gap() -> None:
    assert _role_rank("admin") == -1


@pytest.mark.asyncio
@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: universal local token bypasses actor lookup",
)
async def test_universal_dev_token_bypasses_database_is_a_migration_gap() -> None:
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="dev-token")

    with pytest.raises(HTTPException) as denied:
        await get_current_user(credentials)

    assert denied.value.status_code == 401


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: production can enable demo authentication",
)
def test_production_demo_auth_can_be_enabled_is_a_migration_gap() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            demo_auth_enabled=True,
            secret_key="production-test-secret-key-at-least-32-characters",
            database_url="postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/finops_test",
            redis_url="redis://127.0.0.1:6379/15",
        )


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: database permits audit mutation",
)
def test_audit_table_has_no_immutability_trigger_is_a_migration_gap() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "0001", "--sql"],
        cwd=API_ROOT,
        env=os.environ.copy(),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    assert "CREATE TRIGGER" in result.stdout.upper()
