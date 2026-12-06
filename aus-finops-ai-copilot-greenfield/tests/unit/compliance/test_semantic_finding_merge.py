from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.services.compliance_service import ComplianceService, ComplianceValidationError
from packages.schemas.agent_output_types import ComplianceAgentProposal, SemanticFindingProposal
from packages.schemas.agent_types import AgentName, AgentNodeId
from packages.schemas.compliance import DeterministicComplianceResult
from tests.unit.citations.support import seeded_draft


def _ruleset() -> ComplianceRuleSet:
    return ComplianceRuleSet(
        ruleset_version="compliance-v1", finding_severity_floors={}, reviewable_finding_types=frozenset(), hard_block_finding_types=frozenset(), ruleset_hash="a" * 64
    )


@pytest.mark.asyncio
async def test_rejects_semantic_finding_outside_draft_section_or_evidence_scope(session: AsyncSession) -> None:
    context, _, draft_version_id, _ = await seeded_draft(session)
    context = context.model_copy(update={"agent": AgentName.COMPLIANCE, "node_id": AgentNodeId.COMPLIANCE})
    proposal = ComplianceAgentProposal(
        draft_version_id=draft_version_id,
        semantic_finding_proposals=(
            SemanticFindingProposal(finding_type="unsupported_claim", proposed_severity="low", draft_section_id="not_a_section", statement="Unsupported.", evidence_ids=(), reason_code="NO_SUPPORT", required_action="Revise."),
        ), repairable=False, requires_human_review=False,
    )
    deterministic = DeterministicComplianceResult(draft_version_id=draft_version_id, ruleset_version="compliance-v1", result_hash="b" * 64, finding_refs=(), findings=(), hard_blocked=False)
    with pytest.raises(ComplianceValidationError, match="section"):
        await ComplianceService(session, rulesets={"compliance-v1": _ruleset()}).evaluate_candidate(trusted_context=context, proposal=proposal, deterministic_result=deterministic, operation_id=context.operation_id)
