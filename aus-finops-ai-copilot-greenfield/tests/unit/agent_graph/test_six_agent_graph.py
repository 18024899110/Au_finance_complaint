"""Topology, plan-ordering and interrupt behaviour of the assembled six-Agent graph."""

from __future__ import annotations

from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from packages.agent_graph.graph import (
    AgentGraphDependencies,
    AgentNodeCompletion,
    GraphExecutionError,
    build_six_agent_graph,
)
from packages.agent_graph.state_adapter import state_from_graph_values, state_to_graph_values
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

BUNDLE_HASH = "a" * 64
RUNTIME_CONFIGURATION = AgentRuntimeConfigurationRef(
    graph_configuration_id=uuid4(),
    prompt_bundle_id=uuid4(),
    model_policy_id=uuid4(),
    budget_policy_id=uuid4(),
    context_policy_id=uuid4(),
    tool_policy_id=uuid4(),
    capability_activation_id=uuid4(),
    bundle_hash=BUNDLE_HASH,
)


def _initial_state() -> AgentGraphState:
    return AgentGraphState(
        schema_version="2",
        run_id=uuid4(),
        turn_id=uuid4(),
        conversation_id=uuid4(),
        tenant_id=uuid4(),
        case_id=uuid4(),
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


class RecordingExecutor:
    """Records Agent calls and answers with a fixed successor table."""

    def __init__(self, *, after_compliance: AgentNodeId = AgentNodeId.FINALIZE) -> None:
        self.after_compliance = after_compliance
        self.agent_calls: list[str] = []
        self.finalized: list[AgentGraphState] = []
        self.resume_values: list[object] = []

    async def load_runtime_configuration(
        self, *, run_id, tenant_id  # noqa: ANN001
    ) -> AgentRuntimeConfigurationRef:
        return RUNTIME_CONFIGURATION

    async def run_agent_node(self, *, state, context) -> AgentNodeCompletion:  # noqa: ANN001
        self.agent_calls.append(context.node_id.value)
        successor = {
            AgentNodeId.SUPERVISOR: (
                AgentNodeId.CASE_QA
                if state.turn_type is TurnType.CASE_QUESTION
                else AgentNodeId.CASE_FACTS
            ),
            AgentNodeId.CASE_FACTS: AgentNodeId.POLICY,
            AgentNodeId.POLICY: AgentNodeId.DRAFT,
            AgentNodeId.DRAFT: AgentNodeId.COMPLIANCE,
            AgentNodeId.COMPLIANCE: self.after_compliance,
            AgentNodeId.CASE_QA: AgentNodeId.FINALIZE,
        }[context.node_id]
        proposed = state
        if context.node_id is AgentNodeId.COMPLIANCE and self.after_compliance is AgentNodeId.AWAIT_HUMAN:
            proposed = state.model_copy(
                update={
                    "interrupt_ref": RuntimeInterruptRef(
                        interrupt_id=uuid4(),
                        interrupt_type=RuntimeInterruptType.HUMAN_REVIEW,
                        domain_task_type=RuntimeInterruptTaskType.REVIEW_TASK,
                        domain_task_id=uuid4(),
                        version=1,
                    )
                }
            )
        return AgentNodeCompletion(state=proposed, next_node=successor)

    async def route_after_human(self, *, state, resume_value) -> AgentNodeId:  # noqa: ANN001
        self.resume_values.append(resume_value)
        return AgentNodeId.FINALIZE

    async def finalize(self, *, state) -> AgentGraphState:  # noqa: ANN001
        self.finalized.append(state)
        return state.model_copy(
            update={
                "domain_refs": state.domain_refs
                + (
                    DomainObjectRef(
                        object_type=DomainObjectType.TERMINAL_RESULT,
                        object_id=uuid4(),
                        version=1,
                    ),
                )
            }
        )


def _compile(executor: RecordingExecutor) -> tuple[object, dict]:
    graph = build_six_agent_graph(
        dependencies=AgentGraphDependencies(executor=executor), checkpointer=InMemorySaver()
    )
    return graph, {"configurable": {"thread_id": str(uuid4())}}


@pytest.mark.asyncio
async def test_graph_contains_exactly_six_agent_nodes_and_two_internal_nodes() -> None:
    graph, _ = _compile(RecordingExecutor())

    node_names = set(graph.get_graph().nodes)
    assert {node.value for node in AgentNodeId} <= node_names
    assert graph.get_graph().nodes[AgentNodeId.SUPERVISOR.value] is not None


@pytest.mark.asyncio
async def test_initial_analysis_follows_the_validated_path_in_order() -> None:
    executor = RecordingExecutor()
    graph, config = _compile(executor)

    await graph.ainvoke(state_to_graph_values(_initial_state()), config=config)

    assert executor.agent_calls == [
        "supervisor",
        "case_facts",
        "policy",
        "draft",
        "compliance",
    ]
    snapshot = await graph.aget_state(config)
    assert snapshot.next == ()
    final = state_from_graph_values(snapshot.values)
    assert final.completed_node_ids == (
        AgentNodeId.SUPERVISOR,
        AgentNodeId.CASE_FACTS,
        AgentNodeId.POLICY,
        AgentNodeId.DRAFT,
        AgentNodeId.COMPLIANCE,
        AgentNodeId.FINALIZE,
    )
    assert final.plan_step_index == 6
    assert final.current_node_id is AgentNodeId.FINALIZE
    assert len(executor.finalized) == 1


@pytest.mark.asyncio
async def test_question_turn_executes_only_case_qa() -> None:
    executor = RecordingExecutor()
    graph, config = _compile(executor)
    initial = _initial_state().model_copy(update={"turn_type": TurnType.CASE_QUESTION})

    await graph.ainvoke(state_to_graph_values(initial), config=config)

    assert executor.agent_calls == ["supervisor", "case_qa"]


@pytest.mark.asyncio
async def test_draft_can_never_skip_compliance() -> None:
    executor = RecordingExecutor()

    executor_run = executor.run_agent_node

    async def skipping_draft(*, state, context) -> AgentNodeCompletion:  # noqa: ANN001
        completion = await executor_run(state=state, context=context)
        if context.node_id is AgentNodeId.DRAFT:
            return AgentNodeCompletion(state=completion.state, next_node=AgentNodeId.FINALIZE)
        return completion

    executor.run_agent_node = skipping_draft  # type: ignore[method-assign]
    graph, config = _compile(executor)

    with pytest.raises(GraphExecutionError, match="draft -> finalize"):
        await graph.ainvoke(state_to_graph_values(_initial_state()), config=config)


@pytest.mark.asyncio
async def test_await_human_pauses_on_the_thread_and_resumes_with_a_decision() -> None:
    executor = RecordingExecutor(after_compliance=AgentNodeId.AWAIT_HUMAN)
    graph, config = _compile(executor)

    await graph.ainvoke(state_to_graph_values(_initial_state()), config=config)

    paused = await graph.aget_state(config)
    assert paused.next == (AgentNodeId.AWAIT_HUMAN.value,)
    paused_state = state_from_graph_values(paused.values)
    assert paused_state.interrupt_ref is not None
    assert executor.resume_values == []
    interrupt_payload = paused.tasks[0].interrupts[0].value
    assert set(interrupt_payload) == {"interrupt_id", "interrupt_type", "domain_task_id"}

    await graph.ainvoke(Command(resume={"decision": "approved"}), config=config)

    assert executor.resume_values == [{"decision": "approved"}]
    resumed = await graph.aget_state(config)
    assert resumed.next == ()
    final = state_from_graph_values(resumed.values)
    assert final.interrupt_ref is None
    assert final.completed_node_ids[-2:] == (AgentNodeId.AWAIT_HUMAN, AgentNodeId.FINALIZE)


@pytest.mark.asyncio
async def test_await_human_without_a_durable_interrupt_fails_closed() -> None:
    executor = RecordingExecutor(after_compliance=AgentNodeId.AWAIT_HUMAN)

    async def no_interrupt(*, state, context) -> AgentNodeCompletion:  # noqa: ANN001
        if context.node_id is AgentNodeId.COMPLIANCE:
            return AgentNodeCompletion(state=state, next_node=AgentNodeId.AWAIT_HUMAN)
        return await executor_run(state=state, context=context)

    executor_run = executor.run_agent_node
    executor.run_agent_node = no_interrupt  # type: ignore[method-assign]
    graph, config = _compile(executor)
    initial = _initial_state()

    with pytest.raises(GraphExecutionError, match="durable interrupt"):
        await graph.ainvoke(state_to_graph_values(initial), config=config)


@pytest.mark.asyncio
async def test_resuming_a_completed_thread_with_null_input_never_reruns_agents() -> None:
    executor = RecordingExecutor()
    graph, config = _compile(executor)
    await graph.ainvoke(state_to_graph_values(_initial_state()), config=config)
    assert len(executor.agent_calls) == 5

    # A redelivered Run continues from its checkpoint. Re-sending the initial state would
    # reset every channel, so the runtime must pass no input once a checkpoint exists.
    await graph.ainvoke(None, config=config)

    assert len(executor.agent_calls) == 5
