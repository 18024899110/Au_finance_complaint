from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from apps.api.app.services.run_lifecycle_service import (
    ClaimedRun,
    ClaimRejected,
    RunClaimRejectionCode,
)
from apps.worker.worker.runtime.executor import (
    AGENT_GRAPH_NOT_ENABLED,
    GraphRuntimeNotEnabledAdapter,
    PostgresRunExecutor,
    RunExecutorConfig,
)

NOW = datetime(2026, 8, 16, tzinfo=UTC)


class EmptySession:
    async def __aenter__(self) -> EmptySession:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class RecordingLease:
    def __init__(self, claim: ClaimedRun | ClaimRejected) -> None:
        self.claimed = claim
        self.calls: list[tuple[object, str]] = []

    async def claim(self, *, run_id, worker_id, now, lease_duration):
        self.calls.append((run_id, worker_id))
        return self.claimed


class RecordingLifecycle:
    def __init__(self) -> None:
        self.running: list[ClaimedRun] = []
        self.failed: list[tuple[ClaimedRun, str]] = []
        self.completed: list[ClaimedRun] = []

    async def mark_running(self, *, claimed_run: ClaimedRun) -> ClaimedRun:
        self.running.append(claimed_run)
        return claimed_run

    async def fail(self, *, claimed_run: ClaimedRun, error_code: str) -> None:
        self.failed.append((claimed_run, error_code))

    async def complete(self, *, claimed_run: ClaimedRun) -> None:
        self.completed.append(claimed_run)


class RecordingCheckpointer:
    def __init__(self) -> None:
        self.opened = 0

    @asynccontextmanager
    async def open(self):
        self.opened += 1
        yield object()


def claimed_run() -> ClaimedRun:
    run_id = uuid4()
    return ClaimedRun(
        run_id=run_id,
        tenant_id=uuid4(),
        case_id=uuid4(),
        conversation_id=uuid4(),
        turn_id=uuid4(),
        attempt_no=1,
        version=2,
        lease_owner="worker-a",
        lease_expires_at=NOW + timedelta(minutes=1),
        checkpoint_thread_id=str(run_id),
    )


@pytest.mark.asyncio
async def test_disabled_graph_is_recorded_as_a_stable_terminal_run_failure() -> None:
    run = claimed_run()
    lease = RecordingLease(run)
    lifecycle = RecordingLifecycle()
    checkpointer = RecordingCheckpointer()
    executor = PostgresRunExecutor(
        session_factory=lambda: EmptySession(),  # type: ignore[arg-type]
        config=RunExecutorConfig(lease_duration=timedelta(minutes=1)),
        checkpointer_factory=checkpointer,
        graph=GraphRuntimeNotEnabledAdapter(),
        clock=lambda: NOW,
        lease_factory=lambda _: lease,
        lifecycle_factory=lambda _: lifecycle,
    )

    await executor.execute(run_id=run.run_id, worker_id="worker-a")

    assert lease.calls == [(run.run_id, "worker-a")]
    assert lifecycle.running == [run]
    assert lifecycle.failed == [(run, AGENT_GRAPH_NOT_ENABLED)]
    assert lifecycle.completed == []
    assert checkpointer.opened == 1


@pytest.mark.asyncio
async def test_duplicate_delivery_does_not_open_checkpointer_or_change_lifecycle() -> None:
    run_id = uuid4()
    lease = RecordingLease(ClaimRejected(run_id, RunClaimRejectionCode.LEASE_HELD))
    lifecycle = RecordingLifecycle()
    checkpointer = RecordingCheckpointer()
    executor = PostgresRunExecutor(
        session_factory=lambda: EmptySession(),  # type: ignore[arg-type]
        config=RunExecutorConfig(lease_duration=timedelta(minutes=1)),
        checkpointer_factory=checkpointer,
        graph=GraphRuntimeNotEnabledAdapter(),
        clock=lambda: NOW,
        lease_factory=lambda _: lease,
        lifecycle_factory=lambda _: lifecycle,
    )

    await executor.execute(run_id=run_id, worker_id="worker-b")

    assert lifecycle.running == []
    assert lifecycle.failed == []
    assert checkpointer.opened == 0
