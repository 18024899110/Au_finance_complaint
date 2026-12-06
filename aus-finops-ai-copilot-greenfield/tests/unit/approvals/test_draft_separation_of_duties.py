"""Independent-human and current-authorization approval requirements."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.draft import DraftVersion
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    TenantMembership,
)
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.draft_approval_service import DraftApprovalService
from tests.unit.approvals.conftest import (
    ApprovalReadyDraft,
    ReasonProtector,
    create_handler,
    create_reviewer,
)


async def _submission(service: DraftApprovalService, *, actor, draft: ApprovalReadyDraft):
    return await service.submit(
        actor=actor,
        draft_version_id=draft.draft_version_id,
        content_hash=draft.content_hash,
        compliance_evaluation_id=draft.compliance_evaluation_id,
        reason="The Case Handler requests a separate Compliance decision.",
        client_request_id=uuid4(),
    )


async def _approve(service: DraftApprovalService, *, actor, submission_id):
    return await service.decide(
        actor=actor,
        submission_id=submission_id,
        decision="approve",
        reason="Independent Compliance approval.",
        client_request_id=uuid4(),
    )


@pytest.mark.asyncio
async def test_submitter_cannot_approve_even_when_the_same_identity_has_both_roles(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    assert handler.membership_id is not None
    session.add(
        MembershipRoleAssignment(
            membership_id=handler.membership_id, role=HumanRole.COMPLIANCE_REVIEWER.value
        )
    )
    session.add(
        ResourcePermissionGrant(
            membership_id=handler.membership_id,
            resource_type="case",
            resource_id=approval_ready_draft.case_id,
            permission=Permission.DRAFT_APPROVE.value,
        )
    )
    await session.commit()
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await _submission(service, actor=handler, draft=approval_ready_draft)

    with pytest.raises(AuthorizationDenied):
        await _approve(service, actor=handler, submission_id=submission.submission_id)


@pytest.mark.asyncio
async def test_human_content_author_cannot_approve_own_edited_draft(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    reviewer = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    await session.execute(
        update(DraftVersion)
        .where(DraftVersion.draft_version_id == approval_ready_draft.draft_version_id)
        .values(human_content_author_id=reviewer.user_id)
    )
    await session.commit()
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await _submission(service, actor=handler, draft=approval_ready_draft)

    with pytest.raises(AuthorizationDenied):
        await _approve(service, actor=reviewer, submission_id=submission.submission_id)


@pytest.mark.asyncio
async def test_service_accounts_and_unscoped_reviewers_cannot_decide(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    assigned = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    unscoped = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=uuid4()
    )
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await _submission(service, actor=handler, draft=approval_ready_draft)
    service_account = AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.SERVICE_ACCOUNT,
        user_id=None,
        tenant_id=approval_ready_draft.tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="approval-service-account-test",
    )

    for actor in (service_account, unscoped):
        with pytest.raises(AuthorizationDenied):
            await _approve(service, actor=actor, submission_id=submission.submission_id)
    assert assigned.user_id is not None


@pytest.mark.asyncio
async def test_decision_rechecks_current_membership_and_scoped_permission(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    reviewer = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    assert reviewer.membership_id is not None
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await _submission(service, actor=handler, draft=approval_ready_draft)
    await session.execute(
        update(ResourcePermissionGrant)
        .where(
            ResourcePermissionGrant.membership_id == reviewer.membership_id,
            ResourcePermissionGrant.permission == Permission.DRAFT_APPROVE.value,
        )
        .values(status="revoked")
    )
    await session.commit()

    with pytest.raises(AuthorizationDenied):
        await _approve(service, actor=reviewer, submission_id=submission.submission_id)


@pytest.mark.asyncio
async def test_inactive_assigned_reviewer_cannot_decide(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    reviewer = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    assert reviewer.membership_id is not None
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await _submission(service, actor=handler, draft=approval_ready_draft)
    await session.execute(
        update(TenantMembership)
        .where(TenantMembership.membership_id == reviewer.membership_id)
        .values(status="revoked")
    )
    await session.commit()

    with pytest.raises(AuthorizationDenied):
        await _approve(service, actor=reviewer, submission_id=submission.submission_id)


@pytest.mark.asyncio
async def test_unavailable_reviewer_cannot_claim_final_approval(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    reviewer = await create_reviewer(
        actor_factory,
        tenant_id=approval_ready_draft.tenant_id,
        case_id=approval_ready_draft.case_id,
        available=False,
    )
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await _submission(service, actor=handler, draft=approval_ready_draft)

    with pytest.raises(AuthorizationDenied, match="not available"):
        await _approve(service, actor=reviewer, submission_id=submission.submission_id)
