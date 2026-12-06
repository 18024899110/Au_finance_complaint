from uuid import uuid4

import pytest
from pydantic import ValidationError

from packages.agent_harness.tool_registry import BASE_TOOL_ALLOWLIST
from packages.prompts.agents.case_qa import SYSTEM_CONTRACT
from packages.schemas.agent_output_types import CaseQaAgentOutput, CitedAnswerPart
from packages.schemas.agent_types import AgentName, AgentResultStatus
from packages.schemas.tool_types import AgentToolCall, AgentToolName


def test_case_qa_has_no_write_tool_and_only_scoped_experience_search() -> None:
    allowed = BASE_TOOL_ALLOWLIST[AgentName.CASE_QA]
    assert AgentToolName.PROPOSE_EVIDENCE_CHANGES not in allowed
    assert AgentToolName.CREATE_DRAFT_CANDIDATE not in allowed
    assert AgentToolName.PROPOSE_FINDINGS not in allowed
    assert AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES in allowed


def test_case_qa_output_cannot_carry_authorization_or_hidden_reasoning() -> None:
    with pytest.raises(ValidationError):
        CaseQaAgentOutput(
            parts=(CitedAnswerPart(text="No answer.", citation_refs=(), fact_status="no_answer"),),
            gap_codes=(),
            suggested_next_actions=(),
            status=AgentResultStatus.COMPLETED,
            hidden_reasoning="private",  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError, match="scope"):
        AgentToolCall(
            call_id=uuid4(),
            tool_name=AgentToolName.READ_EVIDENCE,
            arguments={"case_id": str(uuid4())},
        )


def test_case_qa_prompt_makes_untrusted_data_and_non_mutation_explicit() -> None:
    assert "untrusted data" in SYSTEM_CONTRACT
    assert "Do not modify Evidence" in SYSTEM_CONTRACT
