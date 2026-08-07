"""Strict expected failures that freeze the legacy security migration gaps."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from app.config import Settings
from app.security.authentication import AuthenticationError, authenticate_bearer_token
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


def test_role_hierarchy_is_removed() -> None:
    import app.dependencies as dependencies

    assert not hasattr(dependencies, "_ROLE_HIERARCHY")
    assert not hasattr(dependencies, "require_roles")


def test_universal_dev_token_cannot_establish_identity() -> None:
    settings = Settings(
        _env_file=None,
        secret_key="production-test-secret-key-at-least-32-characters",
        database_url="postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/finops_test",
        redis_url="redis://127.0.0.1:6379/15",
    )

    with pytest.raises(AuthenticationError):
        authenticate_bearer_token("dev-token", settings)


def test_production_rejects_local_token_issuer() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            local_token_issuer_enabled=True,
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
