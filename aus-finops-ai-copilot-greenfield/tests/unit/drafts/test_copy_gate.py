"""Application-level copy gating for immutable approved Drafts."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.security import AuditLog
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import HumanRole
from apps.api.app.services.draft_content_capability_service import DraftContentCapabilityService
from apps.api.app.services.draft_invalidation_service import DraftInvalidationService
from tests.unit.approvals.conftest import ApprovalReadyDraft
from tests.unit.approvals.test_approval_invalidation import _approve, _system_actor
from tests.unit.exports.test_export_eligibility import _complete_citations


async def _copy_actor(actor_factory, draft: ApprovalReadyDraft, *, case_id=None):
    return await actor_factory(
        tenant_id=draft.tenant_id,
        case_id=case_id or draft.case_id,
        role=HumanRole.CASE_HANDLER,
        permissions=(Permission.DRAFT_READ, Permission.DRAFT_COPY),
    )


@pytest.mark.asyncio
async def test_copy_capabilities_are_false_until_an_exact_current_approval_exists(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    actor = await _copy_actor(actor_factory, approval_ready_draft)

    capabilities = await DraftContentCapabilityService(session).capabilities(
        actor=actor, draft_version_id=approval_ready_draft.draft_version_id
    )

    assert capabilities.can_copy is False
    assert capabilities.can_download is False
    assert capabilities.can_export is False
    assert "approval_not_current" in capabilities.denial_reason_codes


@pytest.mark.asyncio
async def test_explicit_copy_requires_exact_approval_and_writes_a_safe_audit_receipt(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    await _complete_citations(session, approval_ready_draft)
    await _approve(session, draft=approval_ready_draft, actor_factory=actor_factory)
    actor = await _copy_actor(actor_factory, approval_ready_draft)

    payload = await DraftContentCapabilityService(session).copy_payload(
        actor=actor,
        draft_version_id=approval_ready_draft.draft_version_id,
        expected_content_hash=approval_ready_draft.content_hash,
    )

    audit = await session.get(AuditLog, payload.audit_receipt_id)
    assert payload.canonical_content
    assert payload.content_hash == approval_ready_draft.content_hash
    assert audit is not None and audit.action == "draft.copy.granted"
    assert payload.canonical_content not in str(audit.metadata_json)
    assert payload.canonical_content not in str(audit.after_summary)


@pytest.mark.asyncio
async def test_invalidated_approval_immediately_blocks_copy_without_rewriting_history(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    await _complete_citations(session, approval_ready_draft)
    await _approve(session, draft=approval_ready_draft, actor_factory=actor_factory)
    actor = await _copy_actor(actor_factory, approval_ready_draft)
    await DraftInvalidationService(session).invalidate_for_dependency_change(
        actor=_system_actor(approval_ready_draft.tenant_id),
        dependency_type="case_ai_version",
        dependency_id=approval_ready_draft.case_id,
        dependency_version=2,
        reason_code="case_ai_input_changed",
        operation_id=uuid4(),
    )

    with pytest.raises(AuthorizationDenied):
        await DraftContentCapabilityService(session).copy_payload(
            actor=actor,
            draft_version_id=approval_ready_draft.draft_version_id,
            expected_content_hash=approval_ready_draft.content_hash,
        )


@pytest.mark.asyncio
async def test_copy_does_not_disclose_a_draft_outside_the_callers_case_scope(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    actor = await _copy_actor(actor_factory, approval_ready_draft, case_id=uuid4())

    with pytest.raises(AuthorizationDenied):
        await DraftContentCapabilityService(session).capabilities(
            actor=actor, draft_version_id=approval_ready_draft.draft_version_id
        )

    records = list(await session.scalars(select(AuditLog).where(AuditLog.action == "draft.copy.granted")))
    assert records == []
