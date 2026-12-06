from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from apps.api.app.models.conversation import (
    AgentRun,
    AgentRunStatus,
    Case,
    Conversation,
    ConversationMessage,
    ConversationTurn,
    MessageRole,
    TurnStatus,
)
from apps.api.app.models.draft import DraftSection, DraftVersion
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    TenantMembership,
    User,
)
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole, ResourceType
from apps.api.app.services.draft_diff_service import (
    DraftDiffScopeError,
    DraftDiffService,
    build_draft_diff,
)
from apps.api.app.services.draft_service import DraftService
from packages.schemas.agent_types import AgentName, TrustedRunContext
from tests.unit.agent_harness.test_harness_services import _run_and_context
from tests.unit.drafts.test_draft_section_revision import _fact, _proposal, _seed_template


def _section(*, key: str, ordinal: int, text: str, text_hash: str) -> DraftSection:
    return DraftSection(
        section_id=uuid4(),
        tenant_id=uuid4(),
        draft_version_id=uuid4(),
        section_key=key,
        ordinal=ordinal,
        heading_key=key,
        canonical_text=text,
        text_hash=text_hash,
        build_mode="generated",
    )


def _version(*, content_hash: str) -> DraftVersion:
    return DraftVersion(
        draft_version_id=uuid4(),
        tenant_id=uuid4(),
        case_id=uuid4(),
        conversation_id=uuid4(),
        version_no=1,
        origin="agent_generated",
        template_version_id=uuid4(),
        canonical_content="controlled",
        content_hash=content_hash,
        basis_snapshot_id=uuid4(),
        basis_snapshot_hash="a" * 64,
        created_by_type="agent",
        creation_operation_id=uuid4(),
    )


async def _case_reader(
    session, *, tenant_id: UUID, case_ids: tuple[UUID, ...]
) -> AuthorizedActor:
    user = User()
    session.add(user)
    await session.flush()
    membership = TenantMembership(tenant_id=tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add_all(
        (
            MembershipRoleAssignment(
                membership_id=membership.membership_id,
                role=HumanRole.CASE_HANDLER.value,
            ),
            *(
                ResourcePermissionGrant(
                    membership_id=membership.membership_id,
                    resource_type=ResourceType.CASE.value,
                    resource_id=case_id,
                    permission=Permission.DRAFT_READ.value,
                )
                for case_id in case_ids
            ),
        )
    )
    await session.commit()
    return AuthorizedActor(
        actor_id=user.user_id,
        actor_type=ActorType.HUMAN,
        user_id=user.user_id,
        tenant_id=tenant_id,
        membership_id=membership.membership_id,
        roles=frozenset({HumanRole.CASE_HANDLER}),
        direct_permissions=frozenset(),
        correlation_id="draft-diff-test",
    )


async def _second_case_context(
    session, *, tenant_id: UUID, template_context: TrustedRunContext
) -> TrustedRunContext:
    case = Case(tenant_id=tenant_id, version=1)
    session.add(case)
    await session.flush()
    conversation = Conversation(tenant_id=tenant_id, case_id=case.case_id)
    session.add(conversation)
    await session.flush()
    message = ConversationMessage.from_protected_content(
        conversation_id=conversation.conversation_id,
        turn_id=None,
        role=MessageRole.USER,
        content_ciphertext="sealed",
        content_key_ref="test-key",
        content_hash="a" * 64,
        message_type="user_request",
        created_by=None,
        sequence_no=1,
    )
    session.add(message)
    await session.flush()
    turn = ConversationTurn(
        conversation_id=conversation.conversation_id,
        user_message_id=message.message_id,
        turn_type="initial_analysis",
        status=TurnStatus.RUNNING,
        idempotency_key=str(uuid4()),
        request_hash="b" * 64,
    )
    session.add(turn)
    await session.flush()
    run = AgentRun(
        tenant_id=tenant_id,
        case_id=case.case_id,
        conversation_id=conversation.conversation_id,
        turn_id=turn.turn_id,
        attempt_no=1,
        status=AgentRunStatus.RUNNING,
        checkpoint_thread_id=str(uuid4()),
    )
    session.add(run)
    await session.flush()
    return template_context.model_copy(
        update={
            "case_id": case.case_id,
            "conversation_id": conversation.conversation_id,
            "turn_id": turn.turn_id,
            "run_id": run.run_id,
            "operation_id": uuid4(),
        }
    )


def test_build_draft_diff_is_deterministic_for_add_remove_modify_and_unicode() -> None:
    base = _version(content_hash="a" * 64)
    target = _version(content_hash="b" * 64)
    base_sections = (
        _section(key="removed", ordinal=1, text="Old", text_hash="1" * 64),
        _section(key="shared", ordinal=2, text="Café\nvalue", text_hash="2" * 64),
        _section(key="unchanged", ordinal=3, text="Same", text_hash="3" * 64),
    )
    target_sections = (
        _section(key="added", ordinal=1, text="New", text_hash="4" * 64),
        _section(key="shared", ordinal=2, text="Café\nrevised", text_hash="5" * 64),
        _section(key="unchanged", ordinal=3, text="Same", text_hash="3" * 64),
    )

    first = build_draft_diff(
        base=base,
        target=target,
        base_sections=base_sections,
        target_sections=target_sections,
    )
    second = build_draft_diff(
        base=base,
        target=target,
        base_sections=base_sections,
        target_sections=target_sections,
    )

    assert first == second
    assert [(section.section_key, section.change) for section in first.sections] == [
        ("added", "added"),
        ("removed", "removed"),
        ("shared", "modified"),
        ("unchanged", "unchanged"),
    ]
    assert first.sections[0].operations == ("insert:0:0:0:3",)
    assert first.sections[1].operations == ("delete:0:3:0:0",)
    assert first.sections[2].operations
    assert first.sections[3].operations == ()
    assert "Café" not in first.model_dump_json()
    assert "revised" not in first.model_dump_json()


@pytest.mark.asyncio
async def test_compare_authorizes_both_versions_and_supports_same_parent_and_sibling_versions(session) -> None:
    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
        await _seed_template(session)
        evidence_id = (await _fact(session, tenant_id=tenant_id, case_id=context.case_id)).evidence_id
        other_context = await _second_case_context(
            session, tenant_id=tenant_id, template_context=context
        )
        other_evidence_id = (
            await _fact(session, tenant_id=tenant_id, case_id=other_context.case_id)
        ).evidence_id

    draft_service = DraftService(session)
    base = await draft_service.create_from_agent(
        trusted_context=context,
        proposal=_proposal(
            evidence_id=evidence_id,
            affected=("opening", "complaint_summary", "timeline", "assessment", "outcome", "next_steps", "closing"),
        ),
        operation_id=context.operation_id,
    )
    first_revision_context = context.model_copy(update={"operation_id": uuid4()})
    first_revision_proposal = _proposal(
        evidence_id=evidence_id,
        base_draft_version_id=base.draft_version_id,
        affected=("outcome",),
    ).model_copy(
        update={
            "generated_sections": (
                _proposal(
                    evidence_id=evidence_id,
                    base_draft_version_id=base.draft_version_id,
                    affected=("outcome",),
                ).generated_sections[0].model_copy(update={"text": "Outcome revised once."}),
            )
        }
    )
    first_revision = await draft_service.create_from_agent(
        trusted_context=first_revision_context,
        proposal=first_revision_proposal,
        operation_id=first_revision_context.operation_id,
    )
    sibling_context = context.model_copy(update={"operation_id": uuid4()})
    sibling_proposal = _proposal(
        evidence_id=evidence_id,
        base_draft_version_id=base.draft_version_id,
        affected=("timeline",),
    ).model_copy(
        update={
            "generated_sections": (
                _proposal(
                    evidence_id=evidence_id,
                    base_draft_version_id=base.draft_version_id,
                    affected=("timeline",),
                ).generated_sections[0].model_copy(update={"text": "Timeline revised separately."}),
            )
        }
    )
    sibling = await draft_service.create_from_agent(
        trusted_context=sibling_context,
        proposal=sibling_proposal,
        operation_id=sibling_context.operation_id,
    )
    other = await draft_service.create_from_agent(
        trusted_context=other_context,
        proposal=_proposal(
            evidence_id=other_evidence_id,
            affected=("opening", "complaint_summary", "timeline", "assessment", "outcome", "next_steps", "closing"),
        ),
        operation_id=other_context.operation_id,
    )
    actor = await _case_reader(
        session,
        tenant_id=tenant_id,
        case_ids=(context.case_id, other_context.case_id),
    )
    service = DraftDiffService(session)

    same = await service.compare(
        actor=actor,
        base_draft_version_id=base.draft_version_id,
        target_draft_version_id=base.draft_version_id,
    )
    direct_parent = await service.compare(
        actor=actor,
        base_draft_version_id=base.draft_version_id,
        target_draft_version_id=first_revision.draft_version_id,
    )
    siblings = await service.compare(
        actor=actor,
        base_draft_version_id=first_revision.draft_version_id,
        target_draft_version_id=sibling.draft_version_id,
    )

    assert {section.change for section in same.sections} == {"unchanged"}
    assert next(section for section in direct_parent.sections if section.section_key == "outcome").change == "modified"
    assert {
        section.section_key for section in siblings.sections if section.change == "modified"
    } == {"outcome", "timeline"}
    with pytest.raises(DraftDiffScopeError, match="same Case"):
        await service.compare(
            actor=actor,
            base_draft_version_id=base.draft_version_id,
            target_draft_version_id=other.draft_version_id,
        )
    with pytest.raises(DraftDiffScopeError, match="tenant"):
        await service.compare(
            actor=replace(actor, tenant_id=uuid4()),
            base_draft_version_id=base.draft_version_id,
            target_draft_version_id=first_revision.draft_version_id,
        )
