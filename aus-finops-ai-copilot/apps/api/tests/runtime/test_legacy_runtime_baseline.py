"""Freeze legacy API-runtime gaps until the durable runtime replaces them."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest
from app.services.case_service import CaseService

PROJECT_ROOT = Path(__file__).resolve().parents[4]


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: API sends Celery before transactional Outbox commit",
)
def test_legacy_trigger_has_no_transactional_outbox() -> None:
    source = inspect.getsource(CaseService.trigger_workflow)
    assert "outbox_repo.append" in source
    assert "celery_client.send_task" not in source


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: no active-Turn partial unique index exists",
)
def test_runtime_migrations_define_one_active_turn_per_conversation() -> None:
    migrations = "\n".join(
        migration.read_text(encoding="utf-8")
        for migration in (PROJECT_ROOT / "apps" / "api" / "alembic" / "versions").glob("*.py")
    )
    assert "conversations" in migrations
    assert "WHERE status IN ('accepted', 'running', 'cancelling')" in migrations


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: Graph has no PostgreSQL-backed checkpointer",
)
def test_legacy_graph_uses_postgres_checkpointer_with_run_thread_id() -> None:
    graph_source = (PROJECT_ROOT / "packages" / "graph" / "graph.py").read_text(encoding="utf-8")
    assert "PostgresSaver" in graph_source
    assert "thread_id" in graph_source


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: no persistent run-event SSE cursor exists",
)
def test_runtime_defines_persistent_sse_event_cursor() -> None:
    api_source = "\n".join(
        source.read_text(encoding="utf-8")
        for source in (PROJECT_ROOT / "apps" / "api" / "app").rglob("*.py")
    )
    assert "run_events" in api_source
    assert "event_cursor" in api_source


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: workflow start has no cooperative cancellation boundary",
)
def test_legacy_trigger_uses_cancellation_probe() -> None:
    source = inspect.getsource(CaseService.trigger_workflow)
    assert "CancellationProbe" in source
