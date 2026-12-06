from uuid import uuid4

import pytest

from apps.worker.worker.agent.plan06_disabled_ports import (
    Plan06ComplianceDomainNotActive,
    Plan06DraftDomainNotActive,
)
from packages.agent_graph.nodes.compliance import next_node_after_compliance
from packages.agent_graph.nodes.draft import next_node_after_draft
from packages.schemas.agent_output_types import ComplianceAgentProposal, DraftAgentProposal
from packages.schemas.agent_types import AgentName, AgentNodeId
from packages.schemas.compliance import ComplianceStatus
from tests.unit.agent_harness.test_model_gateway import _request_and_context


def _draft_proposal() -> DraftAgentProposal:
    return DraftAgentProposal(
        base_draft_version_id=None,
        affected_section_ids=(),
        preserved_section_ids=(),
        generated_sections=(),
        required_evidence_ids=(),
        required_policy_evidence_ids=(),
        prohibited_commitment_codes=(),
    )


def _compliance_proposal(*, repairable: bool, requires_human_review: bool) -> ComplianceAgentProposal:
    return ComplianceAgentProposal(
        draft_version_id=uuid4(),
        semantic_finding_proposals=(),
        repairable=repairable,
        requires_human_review=requires_human_review,
    )


def test_draft_routes_directly_to_compliance_and_repair_is_bounded() -> None:
    assert next_node_after_draft() is AgentNodeId.COMPLIANCE
    repair = _compliance_proposal(repairable=True, requires_human_review=False)
    assert (
        next_node_after_compliance(
            proposal=repair, persisted_status=ComplianceStatus.PASSED, completed_repair_rounds=0
        )
        is AgentNodeId.DRAFT
    )
    assert (
        next_node_after_compliance(
            proposal=repair, persisted_status=ComplianceStatus.PASSED, completed_repair_rounds=1
        )
        is AgentNodeId.DRAFT
    )
    assert (
        next_node_after_compliance(
            proposal=repair, persisted_status=ComplianceStatus.PASSED, completed_repair_rounds=2
        )
        is AgentNodeId.AWAIT_HUMAN
    )


def test_unresolved_compliance_result_interrupts_for_human_review() -> None:
    unresolved = _compliance_proposal(repairable=False, requires_human_review=True)
    assert (
        next_node_after_compliance(
            proposal=unresolved,
            persisted_status=ComplianceStatus.PASSED,
            completed_repair_rounds=0,
        )
        is AgentNodeId.AWAIT_HUMAN
    )
    with pytest.raises(ValueError, match="outside"):
        next_node_after_compliance(
            proposal=unresolved,
            persisted_status=ComplianceStatus.PASSED,
            completed_repair_rounds=3,
        )


def test_persisted_compliance_risk_cannot_be_lowered_by_model_proposal() -> None:
    harmless = _compliance_proposal(repairable=False, requires_human_review=False)
    assert (
        next_node_after_compliance(
            proposal=harmless,
            persisted_status=ComplianceStatus.BLOCKED,
            completed_repair_rounds=0,
        )
        is AgentNodeId.AWAIT_HUMAN
    )
    assert (
        next_node_after_compliance(
            proposal=harmless,
            persisted_status=ComplianceStatus.REQUIRES_HUMAN_REVIEW,
            completed_repair_rounds=0,
        )
        is AgentNodeId.AWAIT_HUMAN
    )


@pytest.mark.asyncio
async def test_disabled_plan06_ports_return_inactive_without_a_domain_reference() -> None:
    context, _, _ = _request_and_context()
    draft_context = context.model_copy(update={"agent": AgentName.DRAFT, "node_id": AgentNodeId.DRAFT})
    compliance_context = context.model_copy(
        update={"agent": AgentName.COMPLIANCE, "node_id": AgentNodeId.COMPLIANCE}
    )

    draft_result = await Plan06DraftDomainNotActive().create_candidate(
        context=draft_context,
        proposal=_draft_proposal(),
        operation_id=uuid4(),
    )
    compliance_result = await Plan06ComplianceDomainNotActive().evaluate_candidate(
        context=compliance_context,
        proposal=_compliance_proposal(repairable=False, requires_human_review=False),
        operation_id=uuid4(),
    )

    assert (draft_result.status, draft_result.reason_code, draft_result.result_ref) == (
        "capability_not_active",
        "draft_domain_inactive",
        None,
    )
    assert (compliance_result.status, compliance_result.reason_code, compliance_result.result_ref) == (
        "capability_not_active",
        "compliance_domain_inactive",
        None,
    )
