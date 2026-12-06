from __future__ import annotations

from packages.agent_harness.tool_registry import BASE_TOOL_ALLOWLIST
from packages.schemas.agent_types import AgentName
from packages.schemas.tool_types import AgentToolName


def test_only_qa_and_draft_receive_the_historical_experience_search_capability() -> None:
    permitted = {
        agent
        for agent, tools in BASE_TOOL_ALLOWLIST.items()
        if AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES in tools
    }

    assert permitted == {AgentName.CASE_QA, AgentName.DRAFT}
    assert AgentToolName.READ_USED_EXPERIENCE_REFERENCES not in BASE_TOOL_ALLOWLIST[AgentName.CASE_QA]
    assert AgentToolName.READ_USED_EXPERIENCE_REFERENCES not in BASE_TOOL_ALLOWLIST[AgentName.DRAFT]


def test_compliance_can_read_only_used_experience_references_without_searching() -> None:
    compliance_tools = BASE_TOOL_ALLOWLIST[AgentName.COMPLIANCE]

    assert AgentToolName.READ_USED_EXPERIENCE_REFERENCES in compliance_tools
    assert AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES not in compliance_tools
