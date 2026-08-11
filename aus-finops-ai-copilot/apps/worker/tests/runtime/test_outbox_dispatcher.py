"""Pure Outbox Dispatcher routing contracts."""

from __future__ import annotations

import asyncio

import pytest
from worker.dispatchers.outbox_dispatcher import DISPATCH_ROUTES, run_until_stopped
from worker.runtime_config import OutboxDispatcherConfig, RuntimeConfigurationError


def test_agent_run_route_has_no_untrusted_scope_fields() -> None:
    route = DISPATCH_ROUTES["agent.run.requested"]

    assert route.task_name == "worker.tasks.agent.execute_run"
    assert route.queue_name == "agent_interactive"
    assert route.payload_key == "run_id"


def test_dispatcher_process_fails_closed_when_timing_configuration_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in (
        "OUTBOX_DISPATCHER_ID",
        "OUTBOX_BATCH_SIZE",
        "OUTBOX_LEASE_SECONDS",
        "OUTBOX_RETRY_DELAY_SECONDS",
        "OUTBOX_POLL_SECONDS",
    ):
        monkeypatch.delenv(key, raising=False)

    with pytest.raises(RuntimeConfigurationError, match="missing_outbox_dispatcher_id"):
        OutboxDispatcherConfig.from_environment()


def test_dispatcher_process_rejects_non_positive_timing_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OUTBOX_DISPATCHER_ID", "test-dispatcher")
    monkeypatch.setenv("OUTBOX_BATCH_SIZE", "1")
    monkeypatch.setenv("OUTBOX_LEASE_SECONDS", "0")
    monkeypatch.setenv("OUTBOX_RETRY_DELAY_SECONDS", "1")
    monkeypatch.setenv("OUTBOX_POLL_SECONDS", "1")

    with pytest.raises(RuntimeConfigurationError, match="invalid_outbox_lease_seconds"):
        OutboxDispatcherConfig.from_environment()


def test_dispatcher_stops_between_bounded_cycles() -> None:
    class StoppingDispatcher:
        def __init__(self, stop_event: asyncio.Event) -> None:
            self.stop_event = stop_event
            self.calls = 0

        async def dispatch_once(self) -> int:
            self.calls += 1
            self.stop_event.set()
            return 0

    async def scenario() -> None:
        stop_event = asyncio.Event()
        dispatcher = StoppingDispatcher(stop_event)
        await run_until_stopped(  # type: ignore[arg-type]
            dispatcher=dispatcher,
            poll_seconds=1,
            stop_event=stop_event,
        )
        assert dispatcher.calls == 1

    asyncio.run(scenario())
