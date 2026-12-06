from collections.abc import Sequence
from uuid import uuid4

import pytest
from pydantic import BaseModel

from packages.agent_harness.agent_loop import (
    AgentLoopLimitReached,
    AgentLoopToolDenied,
    BoundedAgentLoop,
)
from packages.schemas.tool_types import AgentToolCall, AgentToolName, ToolExecutionResult
from tests.unit.agent_harness.test_model_gateway import _request_and_context


class FinalOutput(BaseModel):
    result: str


class ScriptedModel:
    def __init__(self, decisions: Sequence[BaseModel | AgentToolCall]) -> None:
        self._decisions = list(decisions)
        self.seen_results: list[tuple[ToolExecutionResult, ...]] = []

    async def decide(self, *, tool_results, **kwargs):
        self.seen_results.append(tool_results)
        return self._decisions.pop(0)


class ToolGateway:
    def __init__(self) -> None:
        self.calls = 0

    async def invoke(self, *, context, call: AgentToolCall) -> ToolExecutionResult:
        self.calls += 1
        return ToolExecutionResult(
            call_id=call.call_id,
            tool_name=call.tool_name,
            status="completed",
            untrusted_payload={"source": "untrusted"},
            output_fingerprint="a" * 64,
        )


@pytest.mark.asyncio
async def test_bounded_loop_passes_only_ephemeral_tool_results_to_a_final_structured_output() -> None:
    context, _, ephemeral = _request_and_context()
    model = ScriptedModel(
        [
            AgentToolCall(call_id=uuid4(), tool_name=AgentToolName.READ_EVIDENCE, arguments={}),
            FinalOutput(result="grounded"),
        ]
    )
    gateway = ToolGateway()
    result = await BoundedAgentLoop(model=model, tool_gateway=gateway, max_tool_calls=1).run(
        context=context,
        ephemeral_context=ephemeral,
        output_schema=FinalOutput,
        allowed_tools=frozenset({AgentToolName.READ_EVIDENCE}),
    )
    assert result == FinalOutput(result="grounded")
    assert gateway.calls == 1
    assert model.seen_results[1][0].untrusted_payload == {"source": "untrusted"}


@pytest.mark.asyncio
async def test_bounded_loop_rejects_forbidden_or_excess_tools() -> None:
    context, _, ephemeral = _request_and_context()
    forbidden = ScriptedModel(
        [AgentToolCall(call_id=uuid4(), tool_name=AgentToolName.READ_EVIDENCE, arguments={})]
    )
    with pytest.raises(AgentLoopToolDenied):
        await BoundedAgentLoop(model=forbidden, tool_gateway=ToolGateway(), max_tool_calls=1).run(
            context=context,
            ephemeral_context=ephemeral,
            output_schema=FinalOutput,
            allowed_tools=frozenset(),
        )
    limited = ScriptedModel(
        [AgentToolCall(call_id=uuid4(), tool_name=AgentToolName.READ_EVIDENCE, arguments={})]
    )
    with pytest.raises(AgentLoopLimitReached):
        await BoundedAgentLoop(model=limited, tool_gateway=ToolGateway(), max_tool_calls=0).run(
            context=context,
            ephemeral_context=ephemeral,
            output_schema=FinalOutput,
            allowed_tools=frozenset({AgentToolName.READ_EVIDENCE}),
        )
