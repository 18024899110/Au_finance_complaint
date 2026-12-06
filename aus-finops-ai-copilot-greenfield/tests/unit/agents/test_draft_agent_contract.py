from dataclasses import dataclass
from uuid import uuid4

import pytest

from packages.agents.draft import DraftAgent
from packages.schemas.agent_output_types import (
    DraftAgentProposal,
    DraftCitationIntent,
    DraftSectionProposal,
)
from packages.schemas.agent_types import AgentName, AgentNodeId
from tests.unit.agent_harness.test_model_gateway import _request_and_context


@dataclass
class DraftLoop:
    output: DraftAgentProposal
    allowed_tools: frozenset | None = None

    async def run(self, *, allowed_tools, **kwargs) -> DraftAgentProposal:
        self.allowed_tools = allowed_tools
        return self.output


def _draft_context(ephemeral):
    return ephemeral.model_copy(
        update={
            "agent": AgentName.DRAFT,
            "manifest": ephemeral.manifest.model_copy(update={"agent": AgentName.DRAFT}),
        }
    )


def _proposal(*, citation_evidence_ids=(), citation_policy_evidence_ids=()) -> DraftAgentProposal:
    evidence_id = uuid4()
    policy_id = uuid4()
    return DraftAgentProposal(
        base_draft_version_id=uuid4(),
        affected_section_ids=("outcome",),
        preserved_section_ids=("opening",),
        generated_sections=(
            DraftSectionProposal(
                section_id="outcome",
                text="We will investigate the reported issue.",
                citation_intents=(
                    DraftCitationIntent(
                        claim_text="We will investigate the reported issue.",
                        evidence_ids=citation_evidence_ids or (evidence_id,),
                        policy_evidence_ids=citation_policy_evidence_ids or (policy_id,),
                    ),
                ),
            ),
        ),
        required_evidence_ids=(evidence_id,),
        required_policy_evidence_ids=(policy_id,),
        prohibited_commitment_codes=("refund_guarantee",),
    )


@pytest.mark.asyncio
async def test_draft_agent_uses_only_scoped_evidence_tools_and_returns_a_partitioned_proposal() -> None:
    context, _, ephemeral = _request_and_context()
    context = context.model_copy(update={"agent": AgentName.DRAFT, "node_id": AgentNodeId.DRAFT})
    proposal = _proposal()
    loop = DraftLoop(proposal)

    assert await DraftAgent(loop=loop).run(
        context=context, ephemeral_context=_draft_context(ephemeral)
    ) == proposal
    assert loop.allowed_tools is not None
    assert {tool.value for tool in loop.allowed_tools} == {
        "read_allowed_evidence",
        "read_policy_evidence",
        "create_draft_candidate",
    }
    assert all("experience" not in tool.value for tool in loop.allowed_tools)


@pytest.mark.asyncio
async def test_draft_agent_rejects_citations_outside_the_required_evidence_projection() -> None:
    context, _, ephemeral = _request_and_context()
    context = context.model_copy(update={"agent": AgentName.DRAFT, "node_id": AgentNodeId.DRAFT})

    with pytest.raises(ValueError, match="only required Evidence"):
        await DraftAgent(loop=DraftLoop(_proposal(citation_evidence_ids=(uuid4(),)))).run(
            context=context,
            ephemeral_context=_draft_context(ephemeral),
        )
