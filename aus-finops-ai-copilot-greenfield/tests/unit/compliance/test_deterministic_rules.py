from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.services.deterministic_compliance_service import DeterministicComplianceService
from apps.api.app.services.draft_citation_service import DraftCitationService
from packages.schemas.agent_output_types import DraftCitationIntent
from packages.schemas.agent_types import AgentName, AgentNodeId
from packages.schemas.compliance import FindingSeverity
from tests.unit.citations.support import seeded_draft


def _ruleset() -> ComplianceRuleSet:
    return ComplianceRuleSet(
        ruleset_version="compliance-v1",
        finding_severity_floors={
            "missing_required_citation": FindingSeverity.HIGH,
            "stale_or_inactive_citation_evidence": FindingSeverity.HIGH,
            "stale_case_or_evidence_basis": FindingSeverity.HIGH,
            "high_materiality_unverified_or_disputed_support": FindingSeverity.HIGH,
            "cross_tenant_or_case_citation": FindingSeverity.CRITICAL,
            "policy_version_or_applicability_invalid": FindingSeverity.HIGH,
        },
        reviewable_finding_types=frozenset(),
        hard_block_finding_types=frozenset(
            {
                "missing_required_citation",
                "stale_or_inactive_citation_evidence",
                "stale_case_or_evidence_basis",
                "high_materiality_unverified_or_disputed_support",
                "cross_tenant_or_case_citation",
                "policy_version_or_applicability_invalid",
            }
        ),
        ruleset_hash="b" * 64,
    )


def _all_claim_intents(evidence_id):
    return tuple(
        DraftCitationIntent(
            claim_text=f"Claim {section}.",
            evidence_ids=(evidence_id,),
            policy_evidence_ids=(),
        )
        for section in (
            "opening",
            "complaint_summary",
            "timeline",
            "assessment",
            "outcome",
            "next_steps",
            "closing",
        )
    )


@pytest.mark.asyncio
async def test_incomplete_citations_hard_block_without_model_path(session: AsyncSession) -> None:
    context, _, draft_version_id, _ = await seeded_draft(session)
    service = DeterministicComplianceService(session, rulesets={"compliance-v1": _ruleset()})
    compliance_context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )

    result = await service.evaluate(
        trusted_context=compliance_context,
        draft_version_id=draft_version_id,
        ruleset_version="compliance-v1",
        operation_id=compliance_context.operation_id,
    )

    assert result.hard_blocked is True
    assert len(result.finding_refs) == 1
    assert all(ref.content_hash is not None for ref in result.finding_refs)


@pytest.mark.asyncio
async def test_active_citation_and_preapproval_draft_do_not_require_human_approval(
    session: AsyncSession,
) -> None:
    context, _, draft_version_id, evidence_id = await seeded_draft(session)
    citation_context = context.model_copy(update={"operation_id": uuid4()})
    await DraftCitationService(session).materialize(
        trusted_context=citation_context,
        draft_version_id=draft_version_id,
        citation_intents=_all_claim_intents(evidence_id),
        operation_id=citation_context.operation_id,
    )
    compliance_context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )

    result = await DeterministicComplianceService(
        session, rulesets={"compliance-v1": _ruleset()}
    ).evaluate(
        trusted_context=compliance_context,
        draft_version_id=draft_version_id,
        ruleset_version="compliance-v1",
        operation_id=compliance_context.operation_id,
    )

    assert result.hard_blocked is False
    assert result.finding_refs == ()


@pytest.mark.asyncio
async def test_high_materiality_unverified_evidence_is_a_hard_block(session: AsyncSession) -> None:
    context, tenant_id, draft_version_id, evidence_id = await seeded_draft(session)
    evidence = await session.scalar(select(EvidenceItem).where(EvidenceItem.evidence_id == evidence_id))
    assert evidence is not None
    evidence.materiality = "high"
    evidence.verification_status = "unverified"
    await session.commit()
    citation_context = context.model_copy(update={"operation_id": uuid4()})
    await DraftCitationService(session).materialize(
        trusted_context=citation_context,
        draft_version_id=draft_version_id,
        citation_intents=_all_claim_intents(evidence_id),
        operation_id=citation_context.operation_id,
    )
    compliance_context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    result = await DeterministicComplianceService(
        session, rulesets={"compliance-v1": _ruleset()}
    ).evaluate(
        trusted_context=compliance_context,
        draft_version_id=draft_version_id,
        ruleset_version="compliance-v1",
        operation_id=compliance_context.operation_id,
    )

    assert tenant_id == context.tenant_id
    assert result.hard_blocked is True
    assert len(result.finding_refs) == 1
