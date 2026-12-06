"""Contract checks for the development-account migration's retry behavior."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "apps" / "api" / "alembic" / "versions" / "0048_development_account_governance.py"


def test_development_account_migration_is_safe_when_initial_metadata_already_has_email_column() -> None:
    source = MIGRATION.read_text(encoding="utf-8")

    assert "inspect(bind)" in source
    assert '"normalized_email" not in' in source
    assert 'index["name"] == "uq_users_normalized_email"' in source
