import pytest

from packages.prompts.registry import (
    DEFAULT_PROMPT_CONTRACTS,
    PromptContractUnavailable,
    PromptRegistry,
)
from packages.schemas.agent_types import AgentName


def test_default_registry_resolves_one_immutable_contract_for_every_agent() -> None:
    registry = PromptRegistry()

    resolved = {agent: registry.resolve(agent=agent, approved_version="v1") for agent in AgentName}

    assert set(resolved) == set(AgentName)
    assert {contract.agent for contract in resolved.values()} == set(AgentName)
    assert len({contract.system_contract for contract in resolved.values()}) == len(AgentName)


def test_registry_fails_closed_for_an_unknown_or_stale_contract_version() -> None:
    registry = PromptRegistry()

    with pytest.raises(PromptContractUnavailable):
        registry.resolve(agent=AgentName.POLICY, approved_version="v2")


def test_every_prompt_declares_untrusted_data_and_no_hidden_reasoning_boundary() -> None:
    for contract in DEFAULT_PROMPT_CONTRACTS.values():
        assert "untrusted data" in contract.system_contract
        assert "Do not provide hidden reasoning" in contract.system_contract
