from uuid import uuid4

import pytest
from sqlalchemy import func, select

from apps.api.app.models.conversation import (
    AgentRun,
    ConversationMessage,
    ConversationTurn,
    OutboxEvent,
)
from apps.api.app.models.draft import DraftVersion
from apps.api.app.models.runtime import RunEvent
from apps.api.app.models.security import (
    AuditLog,
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.conversation_runtime import CreateTurnRequest
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import HumanRole, ResourceType
from apps.api.app.services.audit_service import AuditService
from apps.api.app.services.conversation_service import (
    ConversationBusyError,
    ReferenceTurnRequest,
    TurnRequest,
)
from packages.schemas.agent_types import TurnIntent
from packages.schemas.runtime_state import TurnType
from tests.unit.drafts.test_manual_draft_edit import _sections, _seed_editable_draft, _service


@pytest.mark.asyncio
async def test_duplicate_manual_edit_replays_exact_draft_turn_run_and_initial_sse(session) -> None:
    actor, base, _, conversation_service = await _seed_editable_draft(session)
    request_id = uuid4()
    service = _service(session, conversation_service)

    first = await service.save_and_start_validation(
        actor=actor,
        base_draft_version_id=base.draft_version_id,
        sections=_sections(),
        base_content_hash=base.content_hash,
        client_request_id=request_id,
    )
    replay = await service.save_and_start_validation(
        actor=actor,
        base_draft_version_id=base.draft_version_id,
        sections=_sections(),
        base_content_hash=base.content_hash,
        client_request_id=request_id,
    )

    assert replay.draft == first.draft
    assert replay.accepted_turn.was_duplicate
    assert replay.accepted_turn.run.run_id == first.accepted_turn.run.run_id
    assert await session.scalar(select(func.count()).select_from(ConversationMessage)) == 1
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    assert await session.scalar(select(func.count()).select_from(AgentRun)) == 1
    assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 1
    events = list(await session.scalars(select(RunEvent)))
    assert [(event.event_type, event.payload) for event in events] == [
        ("run_queued", {"attempt_no": 1})
    ]
    expected_hash = ReferenceTurnRequest(
        conversation_id=first.accepted_turn.turn.conversation_id,
        turn_type="manual_draft_validation",
        reference_type="draft_version",
        reference_id=first.draft.draft_version_id,
        reference_hash=first.draft.content_hash,
        idempotency_key=str(request_id),
    ).request_hash()
    assert first.accepted_turn.message.content_hash == expected_hash


def test_manual_draft_validation_type_is_consistent_across_runtime_contracts() -> None:
    assert TurnIntent.MANUAL_EDIT_VALIDATION.value == "manual_draft_validation"
    assert TurnType.MANUAL_EDIT_VALIDATION.value == "manual_draft_validation"
    assert CreateTurnRequest(message="reference only", turn_type="manual_draft_validation").turn_type == (
        "manual_draft_validation"
    )


@pytest.mark.asyncio
async def test_manual_edit_rolls_back_draft_turn_sse_outbox_and_audit_together(
    session, monkeypatch
) -> None:
    actor, base, _, conversation_service = await _seed_editable_draft(session)
    service = _service(session, conversation_service)

    async def fail_audit(self, event):
        del self, event
        raise RuntimeError("test audit failure")

    monkeypatch.setattr(AuditService, "record", fail_audit)
    with pytest.raises(RuntimeError, match="test audit failure"):
        await service.save_and_start_validation(
            actor=actor,
            base_draft_version_id=base.draft_version_id,
            sections=_sections(),
            base_content_hash=base.content_hash,
            client_request_id=uuid4(),
        )

    assert await session.scalar(select(func.count()).select_from(DraftVersion)) == 1
    assert await session.scalar(select(func.count()).select_from(ConversationMessage)) == 0
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 0
    assert await session.scalar(select(func.count()).select_from(AgentRun)) == 0
    assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 0
    assert await session.scalar(select(func.count()).select_from(RunEvent)) == 0
    assert await session.scalar(select(func.count()).select_from(AuditLog)) == 0


@pytest.mark.asyncio
async def test_active_turn_and_compliance_reviewer_cannot_save_manual_edit(session) -> None:
    actor, base, conversation, conversation_service = await _seed_editable_draft(session)
    case_id = conversation.case_id
    base_draft_version_id = base.draft_version_id
    base_content_hash = base.content_hash
    await conversation_service.accept_turn(
        actor=actor,
        request=TurnRequest(
            conversation_id=conversation.conversation_id,
            turn_type="case_question",
            user_content="An active Turn blocks the edit.",
            idempotency_key="active-turn",
        ),
    )
    with pytest.raises(ConversationBusyError):
        await _service(session, conversation_service).save_and_start_validation(
            actor=actor,
            base_draft_version_id=base_draft_version_id,
            sections=_sections(),
            base_content_hash=base_content_hash,
            client_request_id=uuid4(),
        )

    reviewer = User()
    session.add(reviewer)
    await session.flush()
    membership = TenantMembership(tenant_id=actor.tenant_id, user_id=reviewer.user_id)
    session.add(membership)
    await session.flush()
    session.add_all(
        (
            MembershipRoleAssignment(
                membership_id=membership.membership_id,
                role=HumanRole.COMPLIANCE_REVIEWER.value,
            ),
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case_id,
                permission=Permission.DRAFT_EDIT.value,
            ),
        )
    )
    await session.commit()
    reviewer_actor = await AuthorizationService(SecurityRepository(session)).resolve_human_actor(
        user_id=reviewer.user_id, tenant_id=actor.tenant_id, correlation_id="reviewer-manual-edit"
    )
    await session.commit()
    with pytest.raises(AuthorizationDenied):
        await _service(session, conversation_service).save_and_start_validation(
            actor=reviewer_actor,
            base_draft_version_id=base_draft_version_id,
            sections=_sections(),
            base_content_hash=base_content_hash,
            client_request_id=uuid4(),
        )
