from uuid import uuid4

import pytest

from packages.agent_harness.capability_gate import (
    REQUIRED_INTERACTIVE_CAPABILITIES,
    AgentCapability,
    AgentCapabilityUnavailable,
    CapabilitySnapshot,
    require_interactive_capabilities,
)
from packages.schemas.agent_types import AgentRuntimeConfigurationRef


def _snapshot(active: frozenset[AgentCapability]) -> CapabilitySnapshot:
    return CapabilitySnapshot(
        activation_id=uuid4(),
        active=active,
        configuration_refs=AgentRuntimeConfigurationRef(
            graph_configuration_id=uuid4(), prompt_bundle_id=uuid4(), model_policy_id=uuid4(),
            budget_policy_id=uuid4(), context_policy_id=uuid4(), tool_policy_id=uuid4(),
            capability_activation_id=uuid4(), bundle_hash="a" * 64,
        ),
        snapshot_hash="b" * 64,
    )


def test_interactive_runs_fail_closed_until_every_required_capability_is_active() -> None:
    with pytest.raises(AgentCapabilityUnavailable) as error:
        require_interactive_capabilities(_snapshot(frozenset()))
    assert AgentCapability.DRAFT_DOMAIN in error.value.missing


def test_experience_remains_optional() -> None:
    require_interactive_capabilities(_snapshot(REQUIRED_INTERACTIVE_CAPABILITIES))
