"""Decision, lifecycle, and transactional tests for Draft approval."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import AgentRun, AgentRunStatus, ConversationTurn, TurnStatus
from apps.api.app.models.draft import DraftVersionState
from apps.api.app.models.draft_review import (
    DraftApprovalDecision,
    DraftReviewTask,
    DraftReviewTaskState,
)
from apps.api.app.models.runtime import RunEvent
from apps.api.app.models.security import AuditLog
from apps.api.app.services.audit_service import AuditService
from apps.api.app.services.draft_approval_service import DraftApprovalService
from packages.schemas.drafts import DraftLifecycleStatus
from tests.unit.approvals.conftest import (
    ApprovalReadyDraft,
    ReasonProtector,
    create_handler,
    create_reviewer,
)


async def _submission(service: DraftApprovalService, *, handler, draft: ApprovalReadyDraft):
    return await service.submit(
        actor=handler,
        draft_version_id=draft.draft_version_id,
        content_hash=draft.content_hash,
        compliance_evaluation_id=draft.compliance_evaluation_id,
        reason="The Case Handler submits this exact passed Draft for independent approval.",
        client_request_id=uuid4(),
    )


async def _decide(service: DraftApprovalService, *, reviewer, submission_id, decision: str):
    return await service.decide(
        actor=reviewer,
        submission_id=submission_id,
        decision=decision,
        reason="The assigned reviewer recorded an independent decision.",
        client_request_id=uuid4(),
    )


@pytest.mark.asyncio
async def test_independent_approval_updates_exact_state_and_resumes_same_run(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    reviewer = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await _submission(service, handler=handler, draft=approval_ready_draft)

    decision = await _decide(
        service, reviewer=reviewer, submission_id=submission.submission_id, decision="approve"
    )

    assert decision.submission_id == submission.submission_id
    assert decision.decision == "approve"
    assert decision.effective
    state = await session.get(DraftVersionState, approval_ready_draft.draft_version_id)
    record = await session.get(DraftApprovalDecision, decision.decision_id)
    run = await session.get(AgentRun, approval_ready_draft.run_id)
    turn = await session.get(ConversationTurn, approval_ready_draft.turn_id)
    task = await session.scalar(
        select(DraftReviewTask).where(DraftReviewTask.domain_target_id == submission.submission_id)
    )
    assert state is not None and state.lifecycle_status == DraftLifecycleStatus.APPROVED.value
    assert record is not None
    assert record.content_hash == approval_ready_draft.content_hash
    assert record.compliance_evaluation_id == approval_ready_draft.compliance_evaluation_id
    assert record.basis_snapshot_hash == approval_ready_draft.basis_snapshot_hash
    assert record.signed_reason_ciphertext.startswith("sealed:")
    assert task is not None and task.assigned_to == reviewer.user_id
    assert run is not None and run.status == AgentRunStatus.QUEUED
    assert run.checkpoint_thread_id == str(approval_ready_draft.run_id)
    assert turn is not None and turn.status == TurnStatus.RUNNING
    events = list(await session.scalars(select(RunEvent).where(RunEvent.run_id == run.run_id)))
    assert all("independent decision" not in str(event.payload) for event in events)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("decision", "expected_status"),
    (("reject", DraftLifecycleStatus.BLOCKED), ("request_revision", DraftLifecycleStatus.PASSED)),
)
async def test_nonapproval_decisions_are_effective_and_do_not_edit_draft(
    session: AsyncSession,
    approval_ready_draft: ApprovalReadyDraft,
    actor_factory,
    decision: str,
    expected_status: DraftLifecycleStatus,
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    reviewer = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await _submission(service, handler=handler, draft=approval_ready_draft)

    result = await _decide(service, reviewer=reviewer, submission_id=submission.submission_id, decision=decision)

    state = await session.get(DraftVersionState, approval_ready_draft.draft_version_id)
    assert result.decision == decision and result.effective
    assert state is not None and state.lifecycle_status == expected_status.value
    assert await session.scalar(select(func.count()).select_from(DraftApprovalDecision)) == 1


@pytest.mark.asyncio
async def test_decision_is_single_use_and_requires_assigned_final_approval_task(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    reviewer = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await _submission(service, handler=handler, draft=approval_ready_draft)
    first = await _decide(service, reviewer=reviewer, submission_id=submission.submission_id, decision="approve")

    with pytest.raises((RuntimeError, ValueError)):
        await _decide(service, reviewer=reviewer, submission_id=submission.submission_id, decision="approve")

    task = await session.scalar(
        select(DraftReviewTask).where(DraftReviewTask.domain_target_id == submission.submission_id)
    )
    assert task is not None
    task_state = await session.get(DraftReviewTaskState, task.task_id)
    assert task_state is not None and task_state.status == "resolved"
    assert await session.scalar(select(func.count()).select_from(DraftApprovalDecision)) == 1
    assert first.effective


@pytest.mark.asyncio
async def test_decision_rolls_back_when_audit_cannot_be_recorded(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory, monkeypatch
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    reviewer = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await _submission(service, handler=handler, draft=approval_ready_draft)
    audit_count = await session.scalar(select(func.count()).select_from(AuditLog))

    async def fail_audit(self, event):
        del self, event
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(AuditService, "record", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        await _decide(service, reviewer=reviewer, submission_id=submission.submission_id, decision="approve")

    state = await session.get(DraftVersionState, approval_ready_draft.draft_version_id)
    assert state is not None and state.lifecycle_status == DraftLifecycleStatus.APPROVAL_PENDING.value
    assert await session.scalar(select(func.count()).select_from(DraftApprovalDecision)) == 0
    assert await session.scalar(select(func.count()).select_from(AuditLog)) == audit_count
