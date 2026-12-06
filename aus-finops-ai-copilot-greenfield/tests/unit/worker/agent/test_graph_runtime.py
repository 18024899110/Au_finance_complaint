"""SixAgentGraphRuntime and PostgresRunExecutor handle completion, pause and resume."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.ext.asyncio import async_sessionmaker

from apps.api.app.services.run_lifecycle_service import ClaimedRun
from apps.worker.worker.agent.graph_runtime import SixAgentGraphRuntime
from apps.worker.worker.runtime.executor import (
    GraphExecutionStatus,
    PostgresRunExecutor,
    RunExecutorConfig,
)
from packages.agent_graph.graph import (
    AgentGraphDependencies,
    AgentNodeCompletion,
    GraphExecutionError,
    build_six_agent_graph,
)
from packages.schemas.agent_state import AgentGraphState
from packages.schemas.agent_types import AgentNodeId, AgentRuntimeConfigurationRef
from packages.schemas.runtime_state import (
    DomainObjectRef,
    DomainObjectType,
    RuntimeInterruptRef,
    RuntimeInterruptTaskType,
    RuntimeInterruptType,
    TurnType,
)

BUNDLE_HASH = "b" * 64


def _claimed_run() -> ClaimedRun:
    run_id = uuid4()
    return ClaimedRun(
        run_id=run_id,
        tenant_id=uuid4(),
        case_id=uuid4(),
        conversation_id=uuid4(),
        turn_id=uuid4(),
        attempt_no=1,
        version=3,
        lease_owner="worker-1",
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=5),
        checkpoint_thread_id=str(run_id),
    )


def _state_for(claimed_run: ClaimedRun, *, tenant_id=None) -> AgentGraphState:  # noqa: ANN001
    return AgentGraphState(
        schema_version="2",
        run_id=claimed_run.run_id,
        turn_id=claimed_run.turn_id,
        conversation_id=claimed_run.conversation_id,
        tenant_id=tenant_id or claimed_run.tenant_id,
        case_id=claimed_run.case_id,
        triggering_actor_id=uuid4(),
        turn_request_message_id=uuid4(),
        turn_type=TurnType.INITIAL_ANALYSIS,
        runtime_configuration_ref=DomainObjectRef(
            object_type=DomainObjectType.RUNTIME_CONFIGURATION,
            object_id=uuid4(),
            version=1,
            content_hash=BUNDLE_HASH,
        ),
        budget_snapshot_ref=DomainObjectRef(
            object_type=DomainObjectType.BUDGET_SNAPSHOT, object_id=uuid4(), version=1
        ),
    )


class RouteExecutor:
    """Minimal question path: supervisor -> case_qa -> finalize, optionally pausing first."""

    def __init__(self, *, pause: bool = False) -> None:
        self.pause = pause
        self.agent_calls: list[str] = []

    async def load_runtime_configuration(self, *, run_id, tenant_id) -> AgentRuntimeConfigurationRef:  # noqa: ANN001
        return AgentRuntimeConfigurationRef(
            graph_configuration_id=uuid4(),
            prompt_bundle_id=uuid4(),
            model_policy_id=uuid4(),
            budget_policy_id=uuid4(),
            context_policy_id=uuid4(),
            tool_policy_id=uuid4(),
            capability_activation_id=uuid4(),
            bundle_hash=BUNDLE_HASH,
        )

    async def run_agent_node(self, *, state, context) -> AgentNodeCompletion:  # noqa: ANN001
        self.agent_calls.append(context.node_id.value)
        if context.node_id is AgentNodeId.SUPERVISOR:
            return AgentNodeCompletion(state=state, next_node=AgentNodeId.CASE_FACTS)
        if context.node_id in {AgentNodeId.CASE_FACTS, AgentNodeId.POLICY, AgentNodeId.DRAFT}:
            return AgentNodeCompletion(
                state=state,
                next_node={
                    AgentNodeId.CASE_FACTS: AgentNodeId.POLICY,
                    AgentNodeId.POLICY: AgentNodeId.DRAFT,
                    AgentNodeId.DRAFT: AgentNodeId.COMPLIANCE,
                }[context.node_id],
            )
        if self.pause:
            return AgentNodeCompletion(
                state=state.model_copy(
                    update={
                        "interrupt_ref": RuntimeInterruptRef(
                            interrupt_id=uuid4(),
                            interrupt_type=RuntimeInterruptType.HUMAN_REVIEW,
                            domain_task_type=RuntimeInterruptTaskType.REVIEW_TASK,
                            domain_task_id=uuid4(),
                            version=1,
                        )
                    }
                ),
                next_node=AgentNodeId.AWAIT_HUMAN,
            )
        return AgentNodeCompletion(state=state, next_node=AgentNodeId.FINALIZE)

    async def route_after_human(self, *, state, resume_value) -> AgentNodeId:  # noqa: ANN001
        assert resume_value == {"decision": "approved"}
        return AgentNodeId.FINALIZE

    async def finalize(self, *, state) -> AgentGraphState:  # noqa: ANN001
        return state


class FakeBootstrap:
    def __init__(self, *, state: AgentGraphState) -> None:
        self.state = state
        self.resume: object | None = None

    async def initial_state(self, *, claimed_run: ClaimedRun) -> AgentGraphState:
        return self.state

    async def resume_value(self, *, claimed_run: ClaimedRun) -> object | None:
        return self.resume

    async def current_claim(self, *, claimed_run: ClaimedRun) -> ClaimedRun:
        # Node heartbeats advanced the durable Run version three times.
        return replace(claimed_run, version=claimed_run.version + 3)


def _runtime(executor: RouteExecutor, state: AgentGraphState) -> tuple[SixAgentGraphRuntime, FakeBootstrap]:
    bootstrap = FakeBootstrap(state=state)
    graph = build_six_agent_graph(
        dependencies=AgentGraphDependencies(executor=executor), checkpointer=InMemorySaver()
    )
    return SixAgentGraphRuntime(graph=graph, bootstrap=bootstrap), bootstrap


@pytest.mark.asyncio
async def test_fresh_run_completes_with_the_lease_refreshed_claim() -> None:
    claimed = _claimed_run()
    executor = RouteExecutor()
    runtime, _ = _runtime(executor, _state_for(claimed))

    result = await runtime.execute(claimed_run=claimed, thread_id=str(claimed.run_id), checkpointer=object())

    assert result.status is GraphExecutionStatus.COMPLETED
    assert result.claimed_run.version == claimed.version + 3
    assert executor.agent_calls == ["supervisor", "case_facts", "policy", "draft", "compliance"]


@pytest.mark.asyncio
async def test_thread_id_must_equal_the_run_id() -> None:
    claimed = _claimed_run()
    runtime, _ = _runtime(RouteExecutor(), _state_for(claimed))

    with pytest.raises(ValueError, match="invalid_checkpoint_thread"):
        await runtime.execute(claimed_run=claimed, thread_id=str(uuid4()), checkpointer=object())


@pytest.mark.asyncio
async def test_initial_state_from_another_run_is_rejected() -> None:
    claimed = _claimed_run()
    runtime, _ = _runtime(RouteExecutor(), _state_for(_claimed_run()))

    with pytest.raises(GraphExecutionError, match="claimed Run"):
        await runtime.execute(claimed_run=claimed, thread_id=str(claimed.run_id), checkpointer=object())


@pytest.mark.asyncio
async def test_awaiting_human_returns_a_safe_boundary_outcome_and_resumes_once() -> None:
    claimed = _claimed_run()
    executor = RouteExecutor(pause=True)
    runtime, bootstrap = _runtime(executor, _state_for(claimed))

    paused = await runtime.execute(claimed_run=claimed, thread_id=str(claimed.run_id), checkpointer=object())
    assert paused.status is GraphExecutionStatus.AWAITING_HUMAN
    assert len(executor.agent_calls) == 5

    bootstrap.resume = {"decision": "approved"}
    resumed = await runtime.execute(claimed_run=claimed, thread_id=str(claimed.run_id), checkpointer=object())
    assert resumed.status is GraphExecutionStatus.COMPLETED
    # Resume continues from the checkpoint; no Agent node is executed a second time.
    assert len(executor.agent_calls) == 5


@pytest.mark.asyncio
async def test_redelivered_run_continues_from_its_checkpoint_without_rerunning_agents() -> None:
    claimed = _claimed_run()
    executor = RouteExecutor()
    runtime, _ = _runtime(executor, _state_for(claimed))
    await runtime.execute(claimed_run=claimed, thread_id=str(claimed.run_id), checkpointer=object())

    again = await runtime.execute(claimed_run=claimed, thread_id=str(claimed.run_id), checkpointer=object())

    assert again.status is GraphExecutionStatus.COMPLETED
    assert len(executor.agent_calls) == 5


class _Lifecycle:
    def __init__(self) -> None:
        self.completed: list[ClaimedRun] = []
        self.failed: list[str] = []

    async def mark_running(self, *, claimed_run: ClaimedRun) -> ClaimedRun:
        return claimed_run

    async def complete(self, *, claimed_run: ClaimedRun) -> object:
        self.completed.append(claimed_run)

    async def fail(self, *, claimed_run: ClaimedRun, error_code: str) -> object:
        self.failed.append(error_code)


class _CheckpointerFactory:
    def open(self):  # noqa: ANN202
        class _Open:
            async def __aenter__(self) -> object:
                return object()

            async def __aexit__(self, *args: object) -> None:
                return None

        return _Open()


def _executor(graph: object, lifecycle: _Lifecycle, claimed: ClaimedRun) -> PostgresRunExecutor:
    async def _claim(*, run_id, worker_id, now, lease_duration):  # noqa: ANN001
        return claimed

    return PostgresRunExecutor(
        session_factory=async_sessionmaker(),  # never opened: lease and lifecycle are faked
        config=RunExecutorConfig(lease_duration=timedelta(minutes=5)),
        checkpointer_factory=_CheckpointerFactory(),  # type: ignore[arg-type]
        graph=graph,  # type: ignore[arg-type]
        clock=lambda: datetime.now(UTC),
        lease_factory=lambda session: _Lease(_claim),
        lifecycle_factory=lambda session: lifecycle,
    )


class _Lease(_Lifecycle):
    def __init__(self, claim) -> None:  # noqa: ANN001
        super().__init__()
        self._claim = claim

    async def claim(self, *, run_id, worker_id, now, lease_duration):  # noqa: ANN001
        return await self._claim(run_id=run_id, worker_id=worker_id, now=now, lease_duration=lease_duration)


@pytest.mark.asyncio
async def test_run_executor_completes_with_the_lease_refreshed_claim() -> None:
    claimed = _claimed_run()
    refreshed = replace(claimed, version=claimed.version + 3)
    lifecycle = _Lifecycle()

    class _Graph:
        async def execute(self, *, claimed_run, thread_id, checkpointer):  # noqa: ANN001
            from apps.worker.worker.runtime.executor import GraphExecutionResult

            return GraphExecutionResult(status=GraphExecutionStatus.COMPLETED, claimed_run=refreshed)

    await _executor(_Graph(), lifecycle, claimed).execute(run_id=claimed.run_id, worker_id="worker-1")

    assert [run.version for run in lifecycle.completed] == [refreshed.version]
    assert lifecycle.failed == []


@pytest.mark.asyncio
async def test_run_executor_releases_an_awaiting_human_run_without_completing_it() -> None:
    claimed = _claimed_run()
    lifecycle = _Lifecycle()

    class _Graph:
        async def execute(self, *, claimed_run, thread_id, checkpointer):  # noqa: ANN001
            from apps.worker.worker.runtime.executor import GraphExecutionResult

            return GraphExecutionResult(
                status=GraphExecutionStatus.AWAITING_HUMAN, claimed_run=claimed_run
            )

    await _executor(_Graph(), lifecycle, claimed).execute(run_id=claimed.run_id, worker_id="worker-1")

    assert lifecycle.completed == []
    assert lifecycle.failed == []
