from __future__ import annotations

from uuid import NAMESPACE_URL, uuid4, uuid5

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.models.compliance import ComplianceEvaluation, ComplianceFinding
from apps.api.app.models.draft import DraftVersionEvent, DraftVersionState
from apps.api.app.models.security import AuditLog, ResourcePermissionGrant, TenantMembership, User
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole, ResourceType
from apps.api.app.services.compliance_service import ComplianceService
from packages.schemas.agent_output_types import ComplianceAgentProposal, SemanticFindingProposal
from packages.schemas.agent_types import AgentName, AgentNodeId
from packages.schemas.compliance import (
    ComplianceStatus,
    DeterministicComplianceResult,
    DeterministicFindingResult,
    FindingSeverity,
)
from packages.schemas.runtime_state import DomainObjectRef, DomainObjectType
from tests.unit.citations.support import seeded_draft


def _ruleset() -> ComplianceRuleSet:
    return ComplianceRuleSet(
        ruleset_version="compliance-v1",
        finding_severity_floors={
            "unprofessional_wording": FindingSeverity.HIGH,
            "unsupported_claim": FindingSeverity.CRITICAL,
        },
        reviewable_finding_types=frozenset({"unprofessional_wording"}),
        hard_block_finding_types=frozenset(),
        ruleset_hash="d" * 64,
    )


def _deterministic(draft_version_id):
    return DeterministicComplianceResult(
        draft_version_id=draft_version_id,
        ruleset_version="compliance-v1",
        result_hash="e" * 64,
        finding_refs=(),
        findings=(),
        hard_blocked=False,
    )


def _proposal(draft_version_id, evidence_id, *, severity: str = "low") -> ComplianceAgentProposal:
    return ComplianceAgentProposal(
        draft_version_id=draft_version_id,
        semantic_finding_proposals=(
            SemanticFindingProposal(
                finding_type="unprofessional_wording",
                proposed_severity=severity,
                draft_section_id="opening",
                statement="The wording is not professional.",
                evidence_ids=(evidence_id,),
                reason_code="UNPROFESSIONAL_WORDING",
                required_action="Use neutral professional language.",
                suggested_wording="A safer alternative.",
            ),
        ),
        repairable=False,
        requires_human_review=True,
    )


@pytest.mark.asyncio
async def test_persists_reviewable_finding_with_floor_and_cas_events(session: AsyncSession) -> None:
    context, tenant_id, draft_version_id, evidence_id = await seeded_draft(session)
    context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    service = ComplianceService(session, rulesets={"compliance-v1": _ruleset()})
    reference = await service.evaluate_candidate(
        trusted_context=context,
        proposal=_proposal(draft_version_id, evidence_id, severity="low"),
        deterministic_result=_deterministic(draft_version_id),
        operation_id=context.operation_id,
    )

    assert reference.status is ComplianceStatus.REQUIRES_HUMAN_REVIEW
    finding = await session.scalar(select(ComplianceFinding))
    state = await session.scalar(select(DraftVersionState))
    assert finding is not None
    assert finding.final_severity == FindingSeverity.HIGH.value
    assert finding.is_blocking is True
    assert finding.is_reviewable is True
    assert state is not None
    assert state.lifecycle_status == "requires_human_review"
    assert state.latest_compliance_evaluation_id == reference.evaluation_id
    assert state.state_version == 3
    assert [event.to_status for event in await session.scalars(select(DraftVersionEvent).order_by(DraftVersionEvent.created_at))] == [
        "generated", "validating", "requires_human_review"
    ]
    user = User()
    session.add(user)
    await session.flush()
    membership = TenantMembership(tenant_id=tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add(
        ResourcePermissionGrant(
            membership_id=membership.membership_id,
            resource_type=ResourceType.CASE.value,
            resource_id=context.case_id,
            permission=Permission.COMPLIANCE_FINDING_READ.value,
        )
    )
    await session.flush()
    effective = await service.get_effective_result(
        actor=AuthorizedActor(
            actor_id=user.user_id,
            actor_type=ActorType.HUMAN,
            user_id=user.user_id,
            tenant_id=tenant_id,
            membership_id=membership.membership_id,
            roles=frozenset({HumanRole.COMPLIANCE_REVIEWER}),
            direct_permissions=frozenset(),
            correlation_id="test",
        ),
        draft_version_id=draft_version_id,
    )
    assert effective.effective_blocking_finding_ids == (finding.finding_id,)
    assert effective.accepted_reviewable_finding_ids == ()
    audit = await session.scalar(
        select(AuditLog).where(AuditLog.action == "compliance.evaluation_created")
    )
    assert audit is not None
    assert audit.actor_id != context.triggering_actor_id
    assert audit.metadata_json["triggering_actor_id"] == str(context.triggering_actor_id)


@pytest.mark.asyncio
async def test_evaluation_replays_same_operation_without_duplicate_rows(session: AsyncSession) -> None:
    context, _, draft_version_id, evidence_id = await seeded_draft(session)
    context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    service = ComplianceService(session, rulesets={"compliance-v1": _ruleset()})
    first = await service.evaluate_candidate(
        trusted_context=context,
        proposal=_proposal(draft_version_id, evidence_id),
        deterministic_result=_deterministic(draft_version_id),
        operation_id=context.operation_id,
    )
    replay = await service.evaluate_candidate(
        trusted_context=context,
        proposal=_proposal(draft_version_id, evidence_id),
        deterministic_result=_deterministic(draft_version_id),
        operation_id=context.operation_id,
    )

    assert replay == first
    assert len(list(await session.scalars(select(ComplianceEvaluation)))) == 1
    assert len(list(await session.scalars(select(ComplianceFinding)))) == 1


@pytest.mark.asyncio
async def test_deterministic_hard_block_cannot_be_lowered_by_semantic_proposal(session: AsyncSession) -> None:
    context, _, draft_version_id, evidence_id = await seeded_draft(session)
    context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    fingerprint = "f" * 64
    finding_ref = DomainObjectRef(
        object_type=DomainObjectType.COMPLIANCE_FINDING,
        object_id=uuid5(NAMESPACE_URL, fingerprint),
        version=1,
        content_hash=fingerprint,
    )
    deterministic = DeterministicComplianceResult(
        draft_version_id=draft_version_id,
        ruleset_version="compliance-v1",
        result_hash="a" * 64,
        finding_refs=(finding_ref,),
        findings=(
            DeterministicFindingResult(
                finding_ref=finding_ref,
                finding_type="unsupported_claim",
                severity=FindingSeverity.CRITICAL,
                blocking=True,
                reviewable=False,
                hard_block=True,
            ),
        ),
        hard_blocked=True,
    )

    result = await ComplianceService(session, rulesets={"compliance-v1": _ruleset()}).evaluate_candidate(
        trusted_context=context,
        proposal=_proposal(draft_version_id, evidence_id, severity="low"),
        deterministic_result=deterministic,
        operation_id=context.operation_id,
    )

    assert result.status is ComplianceStatus.BLOCKED
    findings = list(await session.scalars(select(ComplianceFinding)))
    assert any(item.finding_type == "unsupported_claim" and item.is_hard_block for item in findings)


@pytest.mark.asyncio
async def test_same_type_semantic_critical_finding_is_not_lost_to_deterministic_finding(
    session: AsyncSession,
) -> None:
    context, _, draft_version_id, evidence_id = await seeded_draft(session)
    context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    fingerprint = "1" * 64
    finding_ref = DomainObjectRef(
        object_type=DomainObjectType.COMPLIANCE_FINDING,
        object_id=uuid5(NAMESPACE_URL, fingerprint),
        version=1,
        content_hash=fingerprint,
    )
    deterministic = DeterministicComplianceResult(
        draft_version_id=draft_version_id,
        ruleset_version="compliance-v1",
        result_hash="2" * 64,
        finding_refs=(finding_ref,),
        findings=(
            DeterministicFindingResult(
                finding_ref=finding_ref,
                finding_type="unprofessional_wording",
                severity=FindingSeverity.HIGH,
                blocking=True,
                reviewable=True,
                hard_block=False,
            ),
        ),
        hard_blocked=False,
    )

    result = await ComplianceService(session, rulesets={"compliance-v1": _ruleset()}).evaluate_candidate(
        trusted_context=context,
        proposal=_proposal(draft_version_id, evidence_id, severity="critical"),
        deterministic_result=deterministic,
        operation_id=context.operation_id,
    )

    findings = list(await session.scalars(select(ComplianceFinding)))
    assert result.status is ComplianceStatus.BLOCKED
    assert len(findings) == 2
    assert {item.final_severity for item in findings} == {"high", "critical"}
