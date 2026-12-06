from dataclasses import dataclass

import pytest

from packages.agents.case_qa import CaseQaAgent
from packages.schemas.agent_output_types import CaseQaAgentOutput, CitedAnswerPart
from packages.schemas.agent_types import AgentName, AgentNodeId, AgentResultStatus
from tests.unit.agent_harness.test_model_gateway import _request_and_context


@dataclass
class QaLoop:
    output: CaseQaAgentOutput
    allowed_tools: frozenset | None = None

    async def run(self, *, allowed_tools, **kwargs) -> CaseQaAgentOutput:
        self.allowed_tools = allowed_tools
        return self.output


def _context(ephemeral):
    return ephemeral.model_copy(
        update={
            "agent": AgentName.CASE_QA,
            "manifest": ephemeral.manifest.model_copy(update={"agent": AgentName.CASE_QA}),
        }
    )


@pytest.mark.asyncio
async def test_case_qa_is_read_only_and_requires_a_visible_completed_answer() -> None:
    context, _, ephemeral = _request_and_context()
    context = context.model_copy(update={"agent": AgentName.CASE_QA, "node_id": AgentNodeId.CASE_QA})
    output = CaseQaAgentOutput(
        parts=(CitedAnswerPart(text="No verified answer is available.", citation_refs=(), fact_status="no_answer"),),
        gap_codes=("insufficient_evidence",),
        suggested_next_actions=("Ask a Case Handler to add evidence.",),
        status=AgentResultStatus.COMPLETED,
    )
    loop = QaLoop(output)

    assert await CaseQaAgent(loop=loop).run(context=context, ephemeral_context=_context(ephemeral)) == output
    assert loop.allowed_tools is not None
    assert {tool.value for tool in loop.allowed_tools} == {
        "read_case_projection",
        "read_evidence",
        "read_draft_diff",
        "search_current_case_readonly",
    }


@pytest.mark.asyncio
async def test_case_qa_rejects_a_completed_empty_output() -> None:
    context, _, ephemeral = _request_and_context()
    context = context.model_copy(update={"agent": AgentName.CASE_QA, "node_id": AgentNodeId.CASE_QA})
    output = CaseQaAgentOutput(
        parts=(), gap_codes=("insufficient_evidence",), suggested_next_actions=(), status=AgentResultStatus.COMPLETED
    )

    with pytest.raises(ValueError, match="answer"):
        await CaseQaAgent(loop=QaLoop(output)).run(context=context, ephemeral_context=_context(ephemeral))
