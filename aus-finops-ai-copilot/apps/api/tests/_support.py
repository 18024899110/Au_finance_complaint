"""Pure helpers shared by API test fixtures and focused harness tests."""

import pytest
from sqlalchemy.engine import make_url


def require_safe_test_database_url(raw_url: str) -> str:
    """Reject any PostgreSQL target that is not explicitly named as a test database."""
    database_name = make_url(raw_url).database
    if database_name in {"copilot", "finops"} or not database_name:
        raise pytest.UsageError("TEST_DATABASE_URL must target a dedicated *_test database")
    if not database_name.endswith("_test"):
        raise pytest.UsageError("TEST_DATABASE_URL database name must end with '_test'")
    return raw_url
