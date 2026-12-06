"""Submission gates for exact immutable Draft approval targets."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.compliance import ComplianceFinding
from apps.api.app.models.conversation import Case
from apps.api.app.models.draft import DraftVersionState
from apps.api.app.models.draft_review import DraftApprovalSubmission, DraftReviewTask
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import HumanRole
from apps.api.app.services.audit_service import AuditService
from apps.api.app.services.draft_approval_service import DraftApprovalService
from packages.schemas.drafts import DraftLifecycleStatus
from tests.unit.approvals.conftest import ApprovalReadyDraft, ReasonProtector, create_handler


async def _submit(service: DraftApprovalService, *, actor, draft: ApprovalReadyDraft):
    return await service.submit(
        actor=actor,
        draft_version_id=draft.draft_version_id,
        content_hash=draft.content_hash,
        compliance_evaluation_id=draft.compliance_evaluation_id,
        reason="The Case Handler confirms this exact Draft is ready for independent review.",
        client_request_id=uuid4(),
    )


@pytest.mark.asyncio
async def test_submission_binds_exact_passed_draft_and_opens_final_approval(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    service = DraftApprovalService(session, reason_protector=ReasonProtector())

    submission = await _submit(service, actor=handler, draft=approval_ready_draft)

    assert submission.draft_version_id == approval_ready_draft.draft_version_id
    assert submission.content_hash == approval_ready_draft.content_hash
    assert submission.compliance_evaluation_id == approval_ready_draft.compliance_evaluation_id
    record = await session.get(DraftApprovalSubmission, submission.submission_id)
    state = await session.get(DraftVersionState, approval_ready_draft.draft_version_id)
    task = await session.scalar(
        select(DraftReviewTask).where(DraftReviewTask.domain_target_id == submission.submission_id)
    )
    assert record is not None
    assert record.basis_snapshot_hash == approval_ready_draft.basis_snapshot_hash
    assert record.submitted_by_id == handler.user_id
    assert record.signed_reason_ciphertext.startswith("sealed:")
    assert state is not None and state.lifecycle_status == DraftLifecycleStatus.APPROVAL_PENDING.value
    assert task is not None and task.task_type == "final_approval"


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ("bad_hash", "wrong_evaluation", "unvalidated"))
async def test_submission_rejects_non_exact_or_unvalidated_target(
    session: AsyncSession,
    approval_ready_draft: ApprovalReadyDraft,
    actor_factory,
    target: str,
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    draft_version_id = approval_ready_draft.draft_version_id
    content_hash = approval_ready_draft.content_hash
    evaluation_id = approval_ready_draft.compliance_evaluation_id
    if target == "bad_hash":
        content_hash = "0" * 64
    elif target == "wrong_evaluation":
        evaluation_id = uuid4()
    else:
        await session.execute(
            update(DraftVersionState)
            .where(DraftVersionState.draft_version_id == draft_version_id)
            .values(
                lifecycle_status=DraftLifecycleStatus.GENERATED.value,
                latest_compliance_evaluation_id=None,
            )
        )
        await session.commit()

    with pytest.raises((AuthorizationDenied, RuntimeError, ValueError)):
        await DraftApprovalService(session, reason_protector=ReasonProtector()).submit(
            actor=handler,
            draft_version_id=draft_version_id,
            content_hash=content_hash,
            compliance_evaluation_id=evaluation_id,
            reason="The exact Draft was checked before submission.",
            client_request_id=uuid4(),
        )

    assert await session.scalar(select(func.count()).select_from(DraftApprovalSubmission)) == 0


@pytest.mark.asyncio
async def test_submission_rechecks_current_basis_and_effective_blocking_findings(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    await session.execute(
        update(Case)
        .where(Case.case_id == approval_ready_draft.case_id)
        .values(version=2)
    )
    await session.commit()

    with pytest.raises((RuntimeError, ValueError)):
        await _submit(
            DraftApprovalService(session, reason_protector=ReasonProtector()),
            actor=handler,
            draft=approval_ready_draft,
        )
    assert await session.scalar(select(func.count()).select_from(DraftApprovalSubmission)) == 0


@pytest.mark.asyncio
async def test_submission_rejects_blocking_finding_added_to_latest_evaluation(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    session.add(
        ComplianceFinding(
            tenant_id=approval_ready_draft.tenant_id,
            evaluation_id=approval_ready_draft.compliance_evaluation_id,
            draft_version_id=approval_ready_draft.draft_version_id,
            section_id=None,
            finding_type="unsupported_claim",
            severity_floor="high",
            final_severity="high",
            is_blocking=True,
            is_reviewable=False,
            is_hard_block=True,
            statement="Controlled test finding.",
            reason="unsupported_claim",
            required_action="Remove or support the claim.",
            evidence_refs_hash="c" * 64,
            origin="deterministic",
            fingerprint="d" * 64,
        )
    )
    await session.commit()

    with pytest.raises((RuntimeError, ValueError)):
        await _submit(
            DraftApprovalService(session, reason_protector=ReasonProtector()),
            actor=handler,
            draft=approval_ready_draft,
        )
    assert await session.scalar(select(func.count()).select_from(DraftApprovalSubmission)) == 0


@pytest.mark.asyncio
async def test_submission_requires_scoped_case_handler_and_is_not_duplicated(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    unscoped = await actor_factory(
        tenant_id=approval_ready_draft.tenant_id,
        case_id=uuid4(),
        role=HumanRole.CASE_HANDLER,
        permissions=(Permission.DRAFT_SUBMIT,),
    )
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    service = DraftApprovalService(session, reason_protector=ReasonProtector())

    with pytest.raises(AuthorizationDenied):
        await _submit(service, actor=unscoped, draft=approval_ready_draft)
    first = await _submit(service, actor=handler, draft=approval_ready_draft)
    with pytest.raises((RuntimeError, ValueError)):
        await _submit(service, actor=handler, draft=approval_ready_draft)

    assert await session.scalar(select(func.count()).select_from(DraftApprovalSubmission)) == 1
    assert first.draft_version_id == approval_ready_draft.draft_version_id


@pytest.mark.asyncio
async def test_submission_rolls_back_when_audit_cannot_be_recorded(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory, monkeypatch
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )

    async def fail_audit(self, event):
        del self, event
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(AuditService, "record", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        await _submit(
            DraftApprovalService(session, reason_protector=ReasonProtector()),
            actor=handler,
            draft=approval_ready_draft,
        )

    state = await session.get(DraftVersionState, approval_ready_draft.draft_version_id)
    assert state is not None and state.lifecycle_status == DraftLifecycleStatus.PASSED.value
    assert await session.scalar(select(func.count()).select_from(DraftApprovalSubmission)) == 0
    assert await session.scalar(select(func.count()).select_from(DraftReviewTask)) == 0
