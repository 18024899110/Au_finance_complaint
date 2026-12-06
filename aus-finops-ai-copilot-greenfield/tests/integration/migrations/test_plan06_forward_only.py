"""Plan 06 immutable history intentionally has no destructive downgrade."""

from __future__ import annotations

import importlib.util

import pytest

from tests.support.paths import repository_root

MIGRATION = (
    repository_root(__file__)
    / "apps"
    / "api"
    / "alembic"
    / "versions"
    / "0032_draft_compliance_export_expand.py"
)


def test_plan06_downgrade_is_explicitly_forward_only() -> None:
    spec = importlib.util.spec_from_file_location("plan06_expand", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(RuntimeError, match="forward-only"):
        module.downgrade()
