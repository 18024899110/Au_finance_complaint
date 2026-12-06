"""Exact dependency impact tests for immutable Draft approval invalidation."""

from __future__ import annotations

from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import Case
from apps.api.app.models.draft import DraftBasisItem, DraftVersion
from apps.api.app.models.draft_review import DraftApprovalInvalidation
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.models.policy import TenantPolicy, TenantPolicyVersion
from apps.api.app.services.draft_invalidation_service import DraftInvalidationService
from tests.unit.approvals.conftest import ApprovalReadyDraft
from tests.unit.approvals.test_approval_invalidation import _approve, _system_actor


async def _basis_evidence(session: AsyncSession, draft: ApprovalReadyDraft) -> EvidenceItem:
    item = await session.scalar(
        select(EvidenceItem)
        .join(DraftBasisItem, DraftBasisItem.evidence_id == EvidenceItem.evidence_id)
        .where(
            DraftBasisItem.snapshot_id
            == select(DraftVersion.basis_snapshot_id)
            .where(DraftVersion.draft_version_id == draft.draft_version_id)
            .scalar_subquery()
        )
    )
    assert item is not None
    return item


async def _policy_basis_evidence(session: AsyncSession, draft: ApprovalReadyDraft) -> EvidenceItem:
    version = await session.get(DraftVersion, draft.draft_version_id)
    assert version is not None
    evidence = EvidenceItem(
        tenant_id=draft.tenant_id,
        case_id=draft.case_id,
        source_id=uuid4(),
        source_version_id=uuid4(),
        statement="policy test evidence",
        claim_type="policy_rule",
        verification_status="verified",
        materiality="high",
        lifecycle_status="active",
        locator={},
        created_by_type="system",
        content_hash="r" * 64,
        version=1,
    )
    session.add(evidence)
    await session.flush()
    session.add(
        DraftBasisItem(
            tenant_id=draft.tenant_id,
            case_id=draft.case_id,
            snapshot_id=version.basis_snapshot_id,
            evidence_id=evidence.evidence_id,
            evidence_version=evidence.version,
            evidence_content_hash=evidence.content_hash,
            citation_role="policy",
        )
    )
    await session.commit()
    return evidence


async def _invalidate(
    service: DraftInvalidationService,
    *,
    actor,
    dependency_type: str,
    dependency_id: UUID,
    dependency_version: int,
    reason_code: str,
) -> tuple[UUID, ...]:
    return await service.invalidate_for_dependency_change(
        actor=actor,
        dependency_type=dependency_type,
        dependency_id=dependency_id,
        dependency_version=dependency_version,
        reason_code=reason_code,
        operation_id=uuid4(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reason_code", "new_status"),
    (
        ("evidence_superseded", "superseded"),
        ("evidence_withdrawn", "withdrawn"),
        ("evidence_status_changed", "disputed"),
    ),
)
async def test_cited_evidence_lifecycle_change_invalidates_only_exact_dependent_approval(
    session: AsyncSession,
    approval_ready_draft: ApprovalReadyDraft,
    actor_factory,
    reason_code: str,
    new_status: str,
) -> None:
    decision_id, _ = await _approve(
        session, draft=approval_ready_draft, actor_factory=actor_factory
    )
    evidence = await _basis_evidence(session, approval_ready_draft)
    evidence.lifecycle_status = new_status
    evidence.version += 1
    await session.commit()

    affected = await _invalidate(
        DraftInvalidationService(session),
        actor=_system_actor(approval_ready_draft.tenant_id),
        dependency_type="evidence",
        dependency_id=evidence.evidence_id,
        dependency_version=evidence.version,
        reason_code=reason_code,
    )

    assert affected == (decision_id,)
    record = await session.scalar(
        select(DraftApprovalInvalidation).where(
            DraftApprovalInvalidation.decision_id == decision_id
        )
    )
    assert record is not None and record.dependency_id == evidence.evidence_id


@pytest.mark.asyncio
async def test_case_ai_version_change_invalidates_approved_draft(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    decision_id, _ = await _approve(
        session, draft=approval_ready_draft, actor_factory=actor_factory
    )
    case = await session.get(Case, approval_ready_draft.case_id)
    assert case is not None
    case.version += 1
    await session.commit()

    affected = await _invalidate(
        DraftInvalidationService(session),
        actor=_system_actor(approval_ready_draft.tenant_id),
        dependency_type="case_ai_version",
        dependency_id=case.case_id,
        dependency_version=case.version,
        reason_code="case_ai_input_changed",
    )

    assert affected == (decision_id,)


@pytest.mark.asyncio
@pytest.mark.parametrize("reason_code", ("policy_withdrawn", "policy_applicability_conflict"))
async def test_policy_withdrawal_or_conflict_invalidates_dependent_approval(
    session: AsyncSession,
    approval_ready_draft: ApprovalReadyDraft,
    actor_factory,
    reason_code: str,
) -> None:
    decision_id, _ = await _approve(
        session, draft=approval_ready_draft, actor_factory=actor_factory
    )
    evidence = await _policy_basis_evidence(session, approval_ready_draft)
    policy = TenantPolicy(
        tenant_id=approval_ready_draft.tenant_id,
        title="test policy",
        product_area="test",
        jurisdiction="AU",
        lifecycle_status="withdrawn" if reason_code == "policy_withdrawn" else "active",
        created_by=uuid4(),
        version=1,
    )
    session.add(policy)
    await session.flush()
    version = TenantPolicyVersion(
        tenant_id=approval_ready_draft.tenant_id,
        policy_id=policy.policy_id,
        source_id=evidence.source_id,
        source_version_id=evidence.source_version_id,
        version_number=1,
        effective_from=date(2026, 1, 1),
        approval_status="approved",
        activation_status="withdrawn" if reason_code == "policy_withdrawn" else "active",
        content_hash="p" * 64,
    )
    session.add(version)
    await session.commit()

    affected = await _invalidate(
        DraftInvalidationService(session),
        actor=_system_actor(approval_ready_draft.tenant_id),
        dependency_type="policy_version",
        dependency_id=version.policy_version_id,
        dependency_version=version.version_number,
        reason_code=reason_code,
    )

    assert affected == (decision_id,)


@pytest.mark.asyncio
async def test_unrelated_evidence_and_replayed_event_do_not_create_extra_invalidations(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    _, _ = await _approve(session, draft=approval_ready_draft, actor_factory=actor_factory)
    unrelated = EvidenceItem(
        tenant_id=approval_ready_draft.tenant_id,
        case_id=approval_ready_draft.case_id,
        source_id=uuid4(),
        source_version_id=uuid4(),
        statement="unrelated test evidence",
        claim_type="fact_claim",
        verification_status="unverified",
        materiality="low",
        lifecycle_status="active",
        locator={},
        created_by_type="system",
        content_hash="u" * 64,
        version=1,
    )
    session.add(unrelated)
    await session.commit()
    service = DraftInvalidationService(session)
    operation_id = uuid4()

    for _ in range(2):
        await service.invalidate_for_dependency_change(
            actor=_system_actor(approval_ready_draft.tenant_id),
            dependency_type="evidence",
            dependency_id=unrelated.evidence_id,
            dependency_version=2,
            reason_code="evidence_withdrawn",
            operation_id=operation_id,
        )

    assert (
        await session.scalar(select(func.count()).select_from(DraftApprovalInvalidation))
    ) == 0
