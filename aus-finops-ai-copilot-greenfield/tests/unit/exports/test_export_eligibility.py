"""Export eligibility must be exact, fresh, scoped, and fail closed."""

from __future__ import annotations

import hashlib
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.compliance import ComplianceFinding
from apps.api.app.models.conversation import Case
from apps.api.app.models.draft import DraftSection, DraftVersionState
from apps.api.app.models.draft_review import DraftApprovalInvalidation
from apps.api.app.models.evidence import DraftCitation, EvidenceItem
from apps.api.app.models.security import KillSwitchScope, KillSwitchState, KillSwitchStatus
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import HumanRole
from apps.api.app.services.draft_invalidation_service import DraftInvalidationService
from apps.api.app.services.export_eligibility_service import ExportEligibilityService
from packages.schemas.drafts import DraftLifecycleStatus
from tests.unit.approvals.conftest import ApprovalReadyDraft
from tests.unit.approvals.test_approval_invalidation import _approve, _system_actor


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def _complete_citations(session: AsyncSession, draft: ApprovalReadyDraft) -> None:
    """Create exact, active fact support for every generated Draft section."""

    evidence = await session.scalar(
        select(EvidenceItem).where(
            EvidenceItem.tenant_id == draft.tenant_id,
            EvidenceItem.case_id == draft.case_id,
            EvidenceItem.lifecycle_status == "active",
        )
    )
    result = await session.scalars(
        select(DraftSection)
        .where(
            DraftSection.tenant_id == draft.tenant_id,
            DraftSection.draft_version_id == draft.draft_version_id,
        )
        .order_by(DraftSection.ordinal)
    )
    sections = tuple(result.all())
    assert evidence is not None and sections
    for section in sections:
        text = section.canonical_text
        session.add(
            DraftCitation(
                tenant_id=draft.tenant_id,
                case_id=draft.case_id,
                draft_version_ref=draft.draft_version_id,
                draft_version_id=draft.draft_version_id,
                section_id=section.section_id,
                claim_hash=_sha256(text),
                span_hash=_sha256(f"{section.section_id}:0:{len(text)}:{text}"),
                claim_start_offset=0,
                claim_end_offset=len(text),
                evidence_id=evidence.evidence_id,
                evidence_version=evidence.version,
                evidence_content_hash=evidence.content_hash,
                citation_role="fact",
                validation_operation_id=uuid4(),
            )
        )
    await session.commit()


async def _exporter(actor_factory, draft: ApprovalReadyDraft, *, case_id=None):
    return await actor_factory(
        tenant_id=draft.tenant_id,
        case_id=case_id or draft.case_id,
        role=HumanRole.CASE_HANDLER,
        permissions=(Permission.DRAFT_EXPORT,),
    )


async def _approved_exportable_draft(session, draft, actor_factory):
    await _complete_citations(session, draft)
    decision_id, _ = await _approve(session, draft=draft, actor_factory=actor_factory)
    return decision_id, await _exporter(actor_factory, draft)


async def _assert_eligible(service, *, actor, draft, decision_id):
    return await service.assert_eligible(
        actor=actor,
        draft_version_id=draft.draft_version_id,
        expected_content_hash=draft.content_hash,
        expected_approval_decision_id=decision_id,
    )


@pytest.mark.asyncio
async def test_eligibility_proof_binds_current_approved_draft_hash_and_basis(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    decision_id, exporter = await _approved_exportable_draft(
        session, approval_ready_draft, actor_factory
    )

    proof = await _assert_eligible(
        ExportEligibilityService(session),
        actor=exporter,
        draft=approval_ready_draft,
        decision_id=decision_id,
    )

    assert proof.draft_version_id == approval_ready_draft.draft_version_id
    assert proof.content_hash == approval_ready_draft.content_hash
    assert proof.approval_decision_id == decision_id
    assert proof.compliance_evaluation_id == approval_ready_draft.compliance_evaluation_id
    assert proof.basis_snapshot_hash == approval_ready_draft.basis_snapshot_hash
    assert len(proof.proof_hash) == 64


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ("content_hash", "approval_decision"))
async def test_eligibility_rejects_an_approval_proof_for_a_different_exact_target(
    session: AsyncSession,
    approval_ready_draft: ApprovalReadyDraft,
    actor_factory,
    target: str,
) -> None:
    decision_id, exporter = await _approved_exportable_draft(
        session, approval_ready_draft, actor_factory
    )
    content_hash = approval_ready_draft.content_hash if target == "approval_decision" else "0" * 64
    approval_id = decision_id if target == "content_hash" else uuid4()

    with pytest.raises((AuthorizationDenied, RuntimeError, ValueError)):
        await ExportEligibilityService(session).assert_eligible(
            actor=exporter,
            draft_version_id=approval_ready_draft.draft_version_id,
            expected_content_hash=content_hash,
            expected_approval_decision_id=approval_id,
        )


@pytest.mark.asyncio
async def test_eligibility_requires_current_case_scope_and_export_permission(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    decision_id, _ = await _approved_exportable_draft(session, approval_ready_draft, actor_factory)
    unscoped = await _exporter(actor_factory, approval_ready_draft, case_id=uuid4())

    with pytest.raises(AuthorizationDenied):
        await _assert_eligible(
            ExportEligibilityService(session),
            actor=unscoped,
            draft=approval_ready_draft,
            decision_id=decision_id,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", ("stale_basis", "missing_citation", "blocking_finding", "policy_gap")
)
async def test_eligibility_rechecks_fresh_basis_citations_and_blockers(
    session: AsyncSession,
    approval_ready_draft: ApprovalReadyDraft,
    actor_factory,
    failure: str,
) -> None:
    decision_id, exporter = await _approved_exportable_draft(
        session, approval_ready_draft, actor_factory
    )
    if failure == "stale_basis":
        await session.execute(
            update(DraftVersionState)
            .where(DraftVersionState.draft_version_id == approval_ready_draft.draft_version_id)
            .values(lifecycle_status=DraftLifecycleStatus.APPROVED.value)
        )
        await session.execute(
            update(Case)
            .where(Case.case_id == approval_ready_draft.case_id)
            .values(version=2)
        )
    elif failure == "missing_citation":
        await session.execute(
            delete(DraftCitation).where(
                DraftCitation.draft_version_id == approval_ready_draft.draft_version_id
            )
        )
    else:
        session.add(
            ComplianceFinding(
                tenant_id=approval_ready_draft.tenant_id,
                evaluation_id=approval_ready_draft.compliance_evaluation_id,
                draft_version_id=approval_ready_draft.draft_version_id,
                section_id=None,
                finding_type="policy_gap" if failure == "policy_gap" else "unsupported_claim",
                severity_floor="high",
                final_severity="high",
                is_blocking=True,
                is_reviewable=False,
                is_hard_block=True,
                statement="test-only blocker",
                reason="unsupported_claim",
                required_action="remove claim",
                evidence_refs_hash="a" * 64,
                origin="deterministic",
                fingerprint=f"{failure}:{uuid4()}",
            )
        )
    await session.commit()

    with pytest.raises((AuthorizationDenied, RuntimeError, ValueError)):
        await _assert_eligible(
            ExportEligibilityService(session),
            actor=exporter,
            draft=approval_ready_draft,
            decision_id=decision_id,
        )


@pytest.mark.asyncio
async def test_eligibility_rejects_invalidated_approval_even_though_history_is_retained(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    decision_id, exporter = await _approved_exportable_draft(
        session, approval_ready_draft, actor_factory
    )
    await DraftInvalidationService(session).invalidate_for_dependency_change(
        actor=_system_actor(approval_ready_draft.tenant_id),
        dependency_type="case_ai_version",
        dependency_id=approval_ready_draft.case_id,
        dependency_version=2,
        reason_code="case_ai_input_changed",
        operation_id=uuid4(),
    )
    assert await session.scalar(
        select(DraftApprovalInvalidation).where(
            DraftApprovalInvalidation.decision_id == decision_id
        )
    ) is not None

    with pytest.raises((AuthorizationDenied, RuntimeError, ValueError)):
        await _assert_eligible(
            ExportEligibilityService(session),
            actor=exporter,
            draft=approval_ready_draft,
            decision_id=decision_id,
        )


@pytest.mark.asyncio
async def test_eligibility_rejects_a_historic_approval_when_draft_is_no_longer_approved(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    decision_id, exporter = await _approved_exportable_draft(
        session, approval_ready_draft, actor_factory
    )
    await session.execute(
        update(DraftVersionState)
        .where(DraftVersionState.draft_version_id == approval_ready_draft.draft_version_id)
        .values(lifecycle_status=DraftLifecycleStatus.BLOCKED.value)
    )
    await session.commit()

    with pytest.raises((AuthorizationDenied, RuntimeError, ValueError)):
        await _assert_eligible(
            ExportEligibilityService(session),
            actor=exporter,
            draft=approval_ready_draft,
            decision_id=decision_id,
        )


@pytest.mark.asyncio
async def test_eligibility_fails_closed_when_draft_export_kill_switch_is_engaged(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    decision_id, exporter = await _approved_exportable_draft(
        session, approval_ready_draft, actor_factory
    )
    session.add(
        KillSwitchState(
            tenant_id=approval_ready_draft.tenant_id,
            scope=KillSwitchScope.FEATURE.value,
            feature_key="draft_export",
            state=KillSwitchStatus.ENGAGED.value,
        )
    )
    await session.commit()

    with pytest.raises(AuthorizationDenied):
        await _assert_eligible(
            ExportEligibilityService(session),
            actor=exporter,
            draft=approval_ready_draft,
            decision_id=decision_id,
        )
