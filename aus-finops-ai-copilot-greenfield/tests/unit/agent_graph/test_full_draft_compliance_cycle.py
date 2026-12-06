"""Pure routing checks for the bounded Draft/Compliance cycle.

The runtime graph executor is intentionally still capability-off.  These tests lock the route that
it must use once it passes persisted Compliance status into the graph state.
"""

from uuid import uuid4

from packages.agent_graph.nodes.compliance import next_node_after_compliance
from packages.agent_graph.nodes.draft import next_node_after_draft
from packages.schemas.agent_output_types import ComplianceAgentProposal
from packages.schemas.agent_types import AgentNodeId
from packages.schemas.compliance import ComplianceStatus


def _proposal(*, repairable: bool) -> ComplianceAgentProposal:
    return ComplianceAgentProposal(
        draft_version_id=uuid4(),
        semantic_finding_proposals=(),
        repairable=repairable,
        requires_human_review=False,
    )


def test_first_draft_and_two_repairs_keep_draft_compliance_pairing_bounded() -> None:
    assert next_node_after_draft() is AgentNodeId.COMPLIANCE
    repair = _proposal(repairable=True)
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


def test_hard_block_and_reviewable_result_interrupt_even_if_model_reports_no_risk() -> None:
    harmless = _proposal(repairable=False)
    for status in (ComplianceStatus.BLOCKED, ComplianceStatus.REQUIRES_HUMAN_REVIEW):
        assert (
            next_node_after_compliance(
                proposal=harmless, persisted_status=status, completed_repair_rounds=0
            )
            is AgentNodeId.AWAIT_HUMAN
        )
