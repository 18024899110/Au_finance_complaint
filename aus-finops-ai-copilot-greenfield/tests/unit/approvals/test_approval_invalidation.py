"""Approval invalidation preserves immutable decisions while removing active eligibility."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.draft import DraftVersion, DraftVersionState
from apps.api.app.models.draft_review import DraftApprovalDecision, DraftApprovalInvalidation
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.audit_service import AuditService
from apps.api.app.services.draft_approval_service import DraftApprovalService
from apps.api.app.services.draft_invalidation_service import DraftInvalidationService
from packages.schemas.drafts import DraftLifecycleStatus
from tests.unit.approvals.conftest import (
    ApprovalReadyDraft,
    ReasonProtector,
    create_handler,
    create_reviewer,
)


async def _approve(
    session: AsyncSession,
    *,
    draft: ApprovalReadyDraft,
    actor_factory,
) -> tuple[UUID, AuthorizedActor]:
    handler = await create_handler(
        actor_factory, tenant_id=draft.tenant_id, case_id=draft.case_id
    )
    reviewer = await create_reviewer(
        actor_factory, tenant_id=draft.tenant_id, case_id=draft.case_id
    )
    approvals = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await approvals.submit(
        actor=handler,
        draft_version_id=draft.draft_version_id,
        content_hash=draft.content_hash,
        compliance_evaluation_id=draft.compliance_evaluation_id,
        reason="approval submission",
        client_request_id=uuid4(),
    )
    decision = await approvals.decide(
        actor=reviewer,
        submission_id=submission.submission_id,
        decision="approve",
        reason="approval decision",
        client_request_id=uuid4(),
    )
    return decision.decision_id, handler


async def _append_child_draft(session: AsyncSession, draft: ApprovalReadyDraft) -> DraftVersion:
    parent = await session.get(DraftVersion, draft.draft_version_id)
    assert parent is not None
    child = DraftVersion(
        draft_version_id=uuid4(),
        tenant_id=parent.tenant_id,
        case_id=parent.case_id,
        conversation_id=parent.conversation_id,
        turn_id=parent.turn_id,
        run_id=parent.run_id,
        parent_version_id=parent.draft_version_id,
        version_no=parent.version_no + 1,
        origin="repaired",
        template_version_id=parent.template_version_id,
        canonical_content=parent.canonical_content,
        content_hash="c" * 64,
        basis_snapshot_id=parent.basis_snapshot_id,
        basis_snapshot_hash=parent.basis_snapshot_hash,
        created_by_type="agent",
        created_by_id=None,
        human_content_author_id=None,
        creation_operation_id=uuid4(),
    )
    session.add(child)
    session.add(
        DraftVersionState(
            draft_version_id=child.draft_version_id,
            tenant_id=child.tenant_id,
            lifecycle_status=DraftLifecycleStatus.GENERATED.value,
            state_version=1,
        )
    )
    await session.commit()
    return child


def _system_actor(tenant_id: UUID) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.SYSTEM,
        user_id=None,
        tenant_id=tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="draft-invalidation-test",
    )


@pytest.mark.asyncio
async def test_child_draft_invalidates_parent_approval_without_rewriting_history(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    decision_id, _ = await _approve(
        session, draft=approval_ready_draft, actor_factory=actor_factory
    )
    child = await _append_child_draft(session, approval_ready_draft)

    invalidated = await DraftInvalidationService(session).invalidate_for_dependency_change(
        actor=_system_actor(approval_ready_draft.tenant_id),
        dependency_type="draft_version",
        dependency_id=approval_ready_draft.draft_version_id,
        dependency_version=child.version_no,
        reason_code="child_draft_created",
        operation_id=uuid4(),
    )

    historic = await session.get(DraftApprovalDecision, decision_id)
    state = await session.get(DraftVersionState, approval_ready_draft.draft_version_id)
    records = list(
        await session.scalars(
            select(DraftApprovalInvalidation).where(
                DraftApprovalInvalidation.decision_id == decision_id
            )
        )
    )
    assert invalidated == (decision_id,)
    assert historic is not None and historic.decision == "approve"
    assert state is not None and state.lifecycle_status == DraftLifecycleStatus.SUPERSEDED.value
    assert len(records) == 1
    assert records[0].dependency_type == "draft_version"
    assert records[0].dependency_id == approval_ready_draft.draft_version_id
    assert records[0].dependency_version == child.version_no
    assert records[0].reason_code == "child_draft_created"


@pytest.mark.asyncio
async def test_duplicate_draft_change_event_does_not_append_duplicate_invalidation(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    _, _ = await _approve(session, draft=approval_ready_draft, actor_factory=actor_factory)
    child = await _append_child_draft(session, approval_ready_draft)
    service = DraftInvalidationService(session)
    operation_id = uuid4()

    await service.invalidate_for_dependency_change(
        actor=_system_actor(approval_ready_draft.tenant_id),
        dependency_type="draft_version",
        dependency_id=approval_ready_draft.draft_version_id,
        dependency_version=child.version_no,
        reason_code="child_draft_created",
        operation_id=operation_id,
    )
    await service.invalidate_for_dependency_change(
        actor=_system_actor(approval_ready_draft.tenant_id),
        dependency_type="draft_version",
        dependency_id=approval_ready_draft.draft_version_id,
        dependency_version=child.version_no,
        reason_code="child_draft_created",
        operation_id=operation_id,
    )

    assert (
        await session.scalar(select(func.count()).select_from(DraftApprovalInvalidation))
    ) == 1


@pytest.mark.asyncio
async def test_invalidation_rolls_back_when_audit_write_fails(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory, monkeypatch
) -> None:
    decision_id, _ = await _approve(
        session, draft=approval_ready_draft, actor_factory=actor_factory
    )

    async def fail_audit(self, event):
        del self, event
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(AuditService, "record", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        await DraftInvalidationService(session).invalidate_for_dependency_change(
            actor=_system_actor(approval_ready_draft.tenant_id),
            dependency_type="case_ai_version",
            dependency_id=approval_ready_draft.case_id,
            dependency_version=2,
            reason_code="case_ai_input_changed",
            operation_id=uuid4(),
        )

    assert await session.get(DraftApprovalDecision, decision_id) is not None
    assert (
        await session.scalar(select(func.count()).select_from(DraftApprovalInvalidation))
    ) == 0
