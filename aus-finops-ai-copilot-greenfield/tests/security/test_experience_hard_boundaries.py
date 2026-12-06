from __future__ import annotations

from apps.api.app.main import app
from packages.agent_harness.tool_registry import BASE_TOOL_ALLOWLIST
from packages.schemas.agent_types import AgentName
from packages.schemas.tool_types import AgentToolName


def test_api_does_not_expose_a_free_form_historical_experience_search_endpoint() -> None:
    paths = app.openapi()["paths"]

    assert "/api/v1/historical-cases" in paths
    assert "410" in paths["/api/v1/historical-cases"]["post"]["responses"]
    assert not any("experience" in path and "search" in path for path in paths)


def test_facts_policy_and_supervisor_cannot_search_or_read_historical_experience() -> None:
    blocked_agents = (AgentName.CASE_FACTS, AgentName.POLICY, AgentName.SUPERVISOR)
    forbidden = {
        AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES,
        AgentToolName.READ_USED_EXPERIENCE_REFERENCES,
    }

    for agent in blocked_agents:
        assert BASE_TOOL_ALLOWLIST[agent].isdisjoint(forbidden)
