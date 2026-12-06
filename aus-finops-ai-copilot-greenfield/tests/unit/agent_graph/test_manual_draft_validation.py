"""Manual Draft validation never permits model output to replace stored human content."""

from packages.agent_graph.nodes.draft import next_node_after_manual_draft_analysis
from packages.schemas.agent_output_types import DraftAgentProposal, DraftSectionProposal
from packages.schemas.agent_types import AgentNodeId


def _proposal(*, opening_text: str) -> DraftAgentProposal:
    return DraftAgentProposal(
        base_draft_version_id=None,
        affected_section_ids=("opening", "closing"),
        preserved_section_ids=(),
        generated_sections=(
            DraftSectionProposal(section_id="opening", text=opening_text, citation_intents=()),
            DraftSectionProposal(section_id="closing", text="Regards.", citation_intents=()),
        ),
        required_evidence_ids=(),
        required_policy_evidence_ids=(),
        prohibited_commitment_codes=(),
    )


def test_manual_draft_analysis_routes_exact_stored_text_to_citation_and_compliance() -> None:
    assert (
        next_node_after_manual_draft_analysis(
            proposal=_proposal(opening_text="We acknowledge the complaint."),
            stored_section_text={"opening": "We acknowledge the complaint.", "closing": "Regards."},
        )
        is AgentNodeId.COMPLIANCE
    )


def test_manual_draft_analysis_rewrite_routes_to_safe_human_review() -> None:
    assert (
        next_node_after_manual_draft_analysis(
            proposal=_proposal(opening_text="We guarantee an immediate refund."),
            stored_section_text={"opening": "We acknowledge the complaint.", "closing": "Regards."},
        )
        is AgentNodeId.AWAIT_HUMAN
    )
