"""Freeze legacy worker-runtime gaps until the durable runtime replaces them."""

from __future__ import annotations

import inspect

import pytest
from worker.celery_app import create_celery_app
from worker.tasks.workflow import execute_complaint_workflow


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: Worker task accepts untrusted scope identifiers",
)
def test_agent_task_payload_contains_only_run_id() -> None:
    signature = inspect.signature(execute_complaint_workflow)
    assert tuple(signature.parameters) == ("self", "run_id")


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: Worker has no Run lease or heartbeat claim",
)
def test_worker_claims_run_lease_and_heartbeats() -> None:
    source = inspect.getsource(execute_complaint_workflow)
    assert "claim_run_lease" in source
    assert "heartbeat_run_lease" in source


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: Worker crash marks a Run failed instead of resuming its checkpoint",
)
def test_worker_crash_resumes_the_same_run() -> None:
    source = inspect.getsource(execute_complaint_workflow)
    assert "_mark_run_failed" not in source
    assert "resume_from_checkpoint" in source


@pytest.mark.xfail(
    strict=True,
    reason="legacy migration gap: Celery result backend is still configured as business state",
)
def test_celery_result_backend_is_not_configured() -> None:
    app = create_celery_app()
    assert app.conf.result_backend is None
