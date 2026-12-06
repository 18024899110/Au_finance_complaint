import asyncio
from dataclasses import dataclass, field
from uuid import uuid4

import pytest
from pydantic import BaseModel, ConfigDict, Field

from packages.agent_harness.tool_gateway import (
    ToolBudgetExceeded,
    ToolCallCancelled,
    ToolCallTimedOut,
    ToolGateway,
    ToolGatewayPolicy,
)
from packages.agent_harness.tool_registry import (
    BASE_TOOL_ALLOWLIST,
    AgentToolRegistry,
    ToolNotAllowedError,
)
from packages.schemas.agent_types import AgentName
from packages.schemas.tool_types import AgentToolCall, AgentToolName, ToolExecutionResult
from tests.unit.agent_harness.test_harness_services import _run_and_context


class ReadEvidenceInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_id: str = Field(min_length=1)


class ReadEvidenceOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str


class EmptyInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class EmptyOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


@dataclass
class GenericHandler:
    name: AgentToolName
    input_schema: type[BaseModel] = EmptyInput
    output_schema: type[BaseModel] = EmptyOutput

    async def execute(self, *, context, validated_arguments: BaseModel) -> ToolExecutionResult:
        return ToolExecutionResult(
            call_id=uuid4(),
            tool_name=self.name,
            status="completed",
            untrusted_payload={},
            output_fingerprint="c" * 64,
        )


@dataclass
class ReadEvidenceHandler:
    name: AgentToolName = AgentToolName.READ_EVIDENCE
    input_schema: type[BaseModel] = ReadEvidenceInput
    output_schema: type[BaseModel] = ReadEvidenceOutput
    seen_arguments: ReadEvidenceInput | None = None

    async def execute(self, *, context, validated_arguments: BaseModel) -> ToolExecutionResult:
        assert isinstance(validated_arguments, ReadEvidenceInput)
        self.seen_arguments = validated_arguments
        return ToolExecutionResult(
            call_id=uuid4(),
            tool_name=self.name,
            status="completed",
            untrusted_payload={"label": f"evidence:{validated_arguments.evidence_id}"},
            output_fingerprint="a" * 64,
        )


@dataclass
class SlowHandler(ReadEvidenceHandler):
    async def execute(self, *, context, validated_arguments: BaseModel) -> ToolExecutionResult:
        await asyncio.sleep(0.05)
        return await super().execute(context=context, validated_arguments=validated_arguments)


@dataclass
class FakeBudget:
    accepted: bool = True
    calls: int = 0

    async def reserve(self, *, context, call_id, tool_name: AgentToolName) -> bool:
        self.calls += 1
        return self.accepted


@dataclass
class FakeCancellation:
    cancelled: bool = False

    async def is_cancelled(self, *, context) -> bool:
        return self.cancelled


@dataclass
class FakeAudit:
    events: list[str] = field(default_factory=list)

    async def started(self, **kwargs) -> None:
        self.events.append("started")

    async def finished(self, *, result, failure_code, **kwargs) -> None:
        self.events.append(f"finished:{result.status}:{failure_code}")


def _gateway(*, handler=None, budget=None, cancellation=None, audit=None, timeout_ms: int = 100):
    registry = AgentToolRegistry((handler or ReadEvidenceHandler(),))
    return ToolGateway(
        registry=registry,
        budget=budget or FakeBudget(),
        cancellation=cancellation or FakeCancellation(),
        audit=audit or FakeAudit(),
        policy=ToolGatewayPolicy(tool_configuration_id=uuid4(), timeout_ms=timeout_ms),
    )


@pytest.mark.asyncio
async def test_gateway_validates_allowed_tool_arguments_and_audits(session) -> None:
    context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
    handler = ReadEvidenceHandler()
    audit = FakeAudit()
    gateway = _gateway(handler=handler, audit=audit)
    call = AgentToolCall(
        call_id=uuid4(), tool_name=AgentToolName.READ_EVIDENCE, arguments={"evidence_id": "ev-7"}
    )

    result = await gateway.invoke(context=context, call=call)

    assert result.call_id == call.call_id
    assert result.untrusted_payload == {"label": "evidence:ev-7"}
    assert handler.seen_arguments == ReadEvidenceInput(evidence_id="ev-7")
    assert audit.events == ["started", "finished:completed:None"]


@pytest.mark.asyncio
async def test_gateway_rejects_cross_agent_calls_and_invalid_output(session) -> None:
    context, _ = await _run_and_context(session, agent=AgentName.POLICY)
    gateway = _gateway()
    call = AgentToolCall(
        call_id=uuid4(), tool_name=AgentToolName.READ_EVIDENCE, arguments={"evidence_id": "ev-7"}
    )

    with pytest.raises(ToolNotAllowedError, match="not allowed"):
        await gateway.invoke(context=context, call=call)

    qa_context = context.model_copy(update={"agent": AgentName.CASE_QA, "node_id": "case_qa"})
    malformed = ReadEvidenceHandler()
    async def invalid_execute(*, context, validated_arguments):
        return ToolExecutionResult(
            call_id=uuid4(), tool_name=AgentToolName.READ_EVIDENCE, status="completed",
            untrusted_payload={"unexpected": "value"}, output_fingerprint="b" * 64,
        )
    malformed.execute = invalid_execute  # type: ignore[method-assign]
    with pytest.raises(ValueError, match="output schema"):
        await _gateway(handler=malformed).invoke(context=qa_context, call=call)


@pytest.mark.asyncio
async def test_gateway_fails_closed_for_budget_cancellation_and_timeout(session) -> None:
    context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
    call = AgentToolCall(
        call_id=uuid4(), tool_name=AgentToolName.READ_EVIDENCE, arguments={"evidence_id": "ev-7"}
    )

    with pytest.raises(ToolBudgetExceeded):
        await _gateway(budget=FakeBudget(accepted=False)).invoke(context=context, call=call)
    with pytest.raises(ToolCallCancelled):
        await _gateway(cancellation=FakeCancellation(cancelled=True)).invoke(context=context, call=call)
    with pytest.raises(ToolCallTimedOut):
        await _gateway(handler=SlowHandler(), timeout_ms=1).invoke(context=context, call=call)


@pytest.mark.asyncio
async def test_registry_exhaustively_enforces_static_agent_allowlists(session) -> None:
    registry = AgentToolRegistry(GenericHandler(name) for name in AgentToolName)
    for agent, allowed_tools in BASE_TOOL_ALLOWLIST.items():
        context, _ = await _run_and_context(session, agent=agent)
        for tool_name in allowed_tools:
            assert registry.resolve(context=context, tool_name=tool_name).name is tool_name
        for tool_name in set(AgentToolName) - allowed_tools:
            with pytest.raises(ToolNotAllowedError):
                registry.resolve(context=context, tool_name=tool_name)
    experience_agents = {
        agent
        for agent, tools in BASE_TOOL_ALLOWLIST.items()
        if AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES in tools
    }
    assert experience_agents == {AgentName.CASE_QA, AgentName.DRAFT}
    assert AgentToolName.READ_USED_EXPERIENCE_REFERENCES in BASE_TOOL_ALLOWLIST[AgentName.COMPLIANCE]
