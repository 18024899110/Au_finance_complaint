from dataclasses import dataclass
from uuid import uuid4

import pytest

from packages.agents.compliance import ComplianceAgent
from packages.schemas.agent_output_types import ComplianceAgentProposal, SemanticFindingProposal
from packages.schemas.agent_types import AgentDomainResultRef, AgentName, AgentNodeId
from tests.unit.agent_harness.test_model_gateway import _request_and_context


@dataclass
class ComplianceLoop:
    output: ComplianceAgentProposal
    calls: int = 0
    allowed_tools: frozenset | None = None

    async def run(self, *, allowed_tools, **kwargs) -> ComplianceAgentProposal:
        self.calls += 1
        self.allowed_tools = allowed_tools
        return self.output


def _compliance_context(ephemeral):
    return ephemeral.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "manifest": ephemeral.manifest.model_copy(update={"agent": AgentName.COMPLIANCE}),
        }
    )


def _deterministic_check() -> AgentDomainResultRef:
    return AgentDomainResultRef(
        result_type="deterministic_compliance_check",
        result_id=uuid4(),
        result_version=1,
    )


def _proposal(*, critical: bool = False, requires_human_review: bool = False) -> ComplianceAgentProposal:
    return ComplianceAgentProposal(
        draft_version_id=uuid4(),
        semantic_finding_proposals=(
            SemanticFindingProposal(
                finding_type="unsupported_claim",
                proposed_severity="critical" if critical else "high",
                draft_section_id="outcome",
                statement="The Draft states an unsupported outcome.",
                evidence_ids=(),
                reason_code="NO_SUPPORT",
                required_action="Add support or qualify the statement.",
            ),
        ),
        repairable=not critical,
        requires_human_review=requires_human_review,
    )


@pytest.mark.asyncio
async def test_compliance_agent_requires_deterministic_check_before_semantic_review() -> None:
    context, _, ephemeral = _request_and_context()
    context = context.model_copy(
        update={"agent": AgentName.COMPLIANCE, "node_id": AgentNodeId.COMPLIANCE}
    )
    proposal = _proposal()
    loop = ComplianceLoop(proposal)

    assert await ComplianceAgent(loop=loop).run(
        context=context,
        ephemeral_context=_compliance_context(ephemeral),
        deterministic_check_ref=_deterministic_check(),
    ) == proposal
    assert loop.allowed_tools is not None
    assert {tool.value for tool in loop.allowed_tools} == {
        "read_full_draft_bundle",
        "read_used_experience_references",
        "run_deterministic_checks",
        "propose_findings",
    }


@pytest.mark.asyncio
async def test_compliance_agent_rejects_semantic_review_without_a_deterministic_check() -> None:
    context, _, ephemeral = _request_and_context()
    context = context.model_copy(
        update={"agent": AgentName.COMPLIANCE, "node_id": AgentNodeId.COMPLIANCE}
    )
    loop = ComplianceLoop(_proposal())
    untrusted_ref = _deterministic_check().model_copy(update={"result_type": "draft_candidate"})

    with pytest.raises(ValueError, match="deterministic compliance check"):
        await ComplianceAgent(loop=loop).run(
            context=context,
            ephemeral_context=_compliance_context(ephemeral),
            deterministic_check_ref=untrusted_ref,
        )
    assert loop.calls == 0


@pytest.mark.asyncio
async def test_compliance_agent_never_treats_a_critical_semantic_finding_as_resolved() -> None:
    context, _, ephemeral = _request_and_context()
    context = context.model_copy(
        update={"agent": AgentName.COMPLIANCE, "node_id": AgentNodeId.COMPLIANCE}
    )

    with pytest.raises(ValueError, match="require human review"):
        await ComplianceAgent(loop=ComplianceLoop(_proposal(critical=True))).run(
            context=context,
            ephemeral_context=_compliance_context(ephemeral),
            deterministic_check_ref=_deterministic_check(),
        )
