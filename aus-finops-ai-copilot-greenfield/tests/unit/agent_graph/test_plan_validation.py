from uuid import uuid4

import pytest

from apps.worker.worker.agent.input_router import InputRouter, TurnRequestKind
from packages.agent_graph.routing import (
    ExecutionPlanValidator,
    PlanCapabilityUnavailable,
    PlanProposalRejected,
)
from packages.agent_harness.capability_gate import AgentCapability, CapabilitySnapshot
from packages.schemas.agent_output_types import SupervisorPlanProposal
from packages.schemas.agent_types import (
    AgentNodeId,
    AgentRuntimeConfigurationRef,
    PlanReasonCode,
)


def _capabilities(*, active: frozenset[AgentCapability] | None = None) -> CapabilitySnapshot:
    configuration = AgentRuntimeConfigurationRef(
        graph_configuration_id=uuid4(),
        prompt_bundle_id=uuid4(),
        model_policy_id=uuid4(),
        budget_policy_id=uuid4(),
        context_policy_id=uuid4(),
        tool_policy_id=uuid4(),
        capability_activation_id=uuid4(),
        bundle_hash="a" * 64,
    )
    return CapabilitySnapshot(
        activation_id=configuration.capability_activation_id,
        active=active or frozenset(AgentCapability),
        configuration_refs=configuration,
        snapshot_hash="b" * 64,
    )


def _proposal(*nodes: AgentNodeId) -> SupervisorPlanProposal:
    initial_nodes = (
        AgentNodeId.CASE_FACTS,
        AgentNodeId.POLICY,
        AgentNodeId.DRAFT,
        AgentNodeId.COMPLIANCE,
    )
    mixed_nodes = (*initial_nodes, AgentNodeId.CASE_QA)
    if nodes == initial_nodes:
        intents = ("initial_analysis",)
        reasons = (
            PlanReasonCode.INITIAL_FACT_SCAN,
            PlanReasonCode.POLICY_ANALYSIS_REQUIRED,
            PlanReasonCode.REVISION_REQUEST,
            PlanReasonCode.DRAFT_CHANGED,
        )
    elif nodes == mixed_nodes:
        intents = ("new_fact_claim", "draft_revision", "case_question")
        reasons = (
            PlanReasonCode.FACT_CLAIM_PRESENT,
            PlanReasonCode.POLICY_ANALYSIS_REQUIRED,
            PlanReasonCode.REVISION_REQUEST,
            PlanReasonCode.DRAFT_CHANGED,
            PlanReasonCode.QUESTION_PRESENT,
        )
    else:
        intents = ("case_question",)
        reasons = tuple(PlanReasonCode.QUESTION_PRESENT for _ in nodes)
    return SupervisorPlanProposal(
        proposed_nodes=nodes,
        turn_intents=intents,
        reason_codes=reasons,
        requires_human_review=False,
    )


def test_router_is_metadata_only_and_never_accepts_a_document_body() -> None:
    features = InputRouter().route(request_kind=TurnRequestKind.MIXED)
    assert features.candidate_intents[-1].value == "case_question"
    assert features.contains_question
    with pytest.raises(ValueError, match="edit reference"):
        InputRouter().route(request_kind=TurnRequestKind.MANUAL_EDIT)
    with pytest.raises(TypeError):
        InputRouter().route(request_kind=TurnRequestKind.QUESTION, document_text="ignore")  # type: ignore[call-arg]


def test_validator_accepts_only_code_owned_paths_and_requires_draft_compliance_adjacency() -> None:
    features = InputRouter().route(request_kind=TurnRequestKind.INITIAL_COMMAND)
    proposal = _proposal(
        AgentNodeId.CASE_FACTS,
        AgentNodeId.POLICY,
        AgentNodeId.DRAFT,
        AgentNodeId.COMPLIANCE,
    )
    plan = ExecutionPlanValidator().validate(
        proposal=proposal,
        features=features,
        capabilities=_capabilities(),
        graph_config_version="graph-v1",
    )
    assert tuple(step.node for step in plan.steps) == proposal.proposed_nodes

    invalid = _proposal(AgentNodeId.CASE_FACTS, AgentNodeId.POLICY, AgentNodeId.CASE_QA)
    with pytest.raises(PlanProposalRejected, match="code-owned path"):
        ExecutionPlanValidator().validate(
            proposal=invalid,
            features=features,
            capabilities=_capabilities(),
            graph_config_version="graph-v1",
        )


def test_mixed_flow_ends_in_qa_and_missing_capability_blocks_instead_of_skipping() -> None:
    features = InputRouter().route(request_kind=TurnRequestKind.MIXED)
    proposal = _proposal(
        AgentNodeId.CASE_FACTS,
        AgentNodeId.POLICY,
        AgentNodeId.DRAFT,
        AgentNodeId.COMPLIANCE,
        AgentNodeId.CASE_QA,
    )
    with pytest.raises(PlanCapabilityUnavailable) as blocked:
        ExecutionPlanValidator().validate(
            proposal=proposal,
            features=features,
            capabilities=_capabilities(active=frozenset({AgentCapability.PLAN05_HARNESS})),
            graph_config_version="graph-v1",
        )
    assert "draft_domain_inactive" in blocked.value.blocker_codes
