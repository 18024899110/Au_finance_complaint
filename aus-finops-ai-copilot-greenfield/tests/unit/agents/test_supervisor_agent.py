from dataclasses import dataclass
from uuid import uuid4

import pytest

from apps.api.app.services.agent_plan_service import AgentPlanService
from apps.worker.worker.agent.input_router import InputRouter, TurnRequestKind
from packages.agent_harness.capability_gate import AgentCapability, CapabilitySnapshot
from packages.agents.supervisor import SupervisorAgent
from packages.schemas.agent_output_types import SupervisorPlanProposal
from packages.schemas.agent_types import AgentName, AgentNodeId, PlanReasonCode
from packages.schemas.context_types import ContextManifestRef, EphemeralAgentContext
from tests.unit.agent_harness.test_harness_services import _run_and_context


@dataclass(frozen=True)
class ProposalProvider:
    proposal: SupervisorPlanProposal

    async def propose(self, **kwargs) -> SupervisorPlanProposal:
        return self.proposal


def _context(context) -> EphemeralAgentContext:
    return EphemeralAgentContext(
        agent=AgentName.SUPERVISOR,
        sections=(),
        total_tokens=0,
        manifest=ContextManifestRef(
            context_manifest_id=uuid4(),
            agent=AgentName.SUPERVISOR,
            prompt_bundle_id=context.runtime_configuration.prompt_bundle_id,
            context_policy_id=context.runtime_configuration.context_policy_id,
            tokenizer_version="test",
            reference_count=0,
            token_count=0,
            manifest_hash="a" * 64,
        ),
    )


@pytest.mark.asyncio
async def test_supervisor_persists_only_its_code_validated_plan(session) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.SUPERVISOR)
        features = InputRouter().route(request_kind=TurnRequestKind.INITIAL_COMMAND)
        proposal = SupervisorPlanProposal(
            turn_intents=features.candidate_intents,
            proposed_nodes=(
                AgentNodeId.CASE_FACTS,
                AgentNodeId.POLICY,
                AgentNodeId.DRAFT,
                AgentNodeId.COMPLIANCE,
            ),
            reason_codes=(
                PlanReasonCode.INITIAL_FACT_SCAN,
                PlanReasonCode.POLICY_ANALYSIS_REQUIRED,
                PlanReasonCode.REVISION_REQUEST,
                PlanReasonCode.DRAFT_CHANGED,
            ),
            requires_human_review=False,
        )
        capabilities = CapabilitySnapshot(
            activation_id=context.runtime_configuration.capability_activation_id,
            active=frozenset(AgentCapability),
            configuration_refs=context.runtime_configuration,
            snapshot_hash="b" * 64,
        )
        plan = await SupervisorAgent(
            proposal_provider=ProposalProvider(proposal), plan_service=AgentPlanService(session)
        ).run(
            context=context,
            ephemeral_context=_context(context),
            features=features,
            capabilities=capabilities,
        )
        assert plan.plan_version == 1
        assert plan.graph_config_version == str(context.runtime_configuration.graph_configuration_id)
