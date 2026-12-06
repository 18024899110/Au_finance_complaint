from importlib.metadata import PackageNotFoundError

import pytest

from apps.worker.worker.runtime.checkpointer import (
    ApprovedCheckpointerDependency,
    CheckpointerUnavailableError,
    PostgresCheckpointerConfig,
    _require_version,
    checkpoint_connection_url,
)


def test_checkpoint_connection_url_forces_a_dedicated_schema() -> None:
    url = checkpoint_connection_url(
        PostgresCheckpointerConfig(
            database_url="postgresql://worker:secret@localhost:5432/copilot",
        )
    )

    assert "options=-c%20search_path%3Dlanggraph_checkpoint" in url


def test_checkpoint_connection_url_rejects_existing_server_options() -> None:
    with pytest.raises(ValueError, match="search_path"):
        checkpoint_connection_url(
            PostgresCheckpointerConfig(
                database_url="postgresql://worker:secret@localhost:5432/copilot?options=-c+search_path%3Dpublic"
            )
        )


def test_checkpoint_schema_rejects_non_portable_identifier() -> None:
    with pytest.raises(ValueError, match="identifier"):
        PostgresCheckpointerConfig(
            database_url="postgresql://worker:secret@localhost:5432/copilot",
            schema="langgraph-checkpoint",
        )


def test_missing_dependency_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(_: str) -> str:
        raise PackageNotFoundError

    monkeypatch.setattr("apps.worker.worker.runtime.checkpointer.version", missing)

    with pytest.raises(CheckpointerUnavailableError, match="not installed"):
        _require_version(
            "langgraph", ApprovedCheckpointerDependency("1.2.11", "3.1.2").langgraph_version
        )
