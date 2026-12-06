from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.drafts.canonicalization import (
    CanonicalDraftSection,
    canonical_section_hash,
    canonicalize_draft,
)
from apps.api.app.domain.drafts.policies import DEVELOPMENT_TEMPLATE_V1
from apps.api.app.models.conversation import Case, Conversation
from apps.api.app.models.draft import (
    DraftBasisSnapshot,
    DraftSection,
    DraftTemplateVersion,
    DraftVersion,
    DraftVersionState,
)
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ResourceType
from apps.api.app.services.conversation_service import (
    ConversationService,
    ProtectedMessageContent,
)
from apps.api.app.services.manual_draft_edit_service import (
    ManualDraftEditError,
    ManualDraftEditLimits,
    ManualDraftEditService,
)
from packages.schemas.drafts import ManualSectionInput


class _Protector:
    def protect(self, *, tenant_id: UUID, plaintext: str) -> ProtectedMessageContent:
        del tenant_id
        return ProtectedMessageContent(ciphertext=f"sealed:{len(plaintext)}", key_ref="test-key")


class _Capabilities:
    async def require_interactive_snapshot(self, *, tenant_id: UUID) -> None:
        del tenant_id


async def _seed_editable_draft(session: AsyncSession):
    tenant = Tenant()
    editor = User()
    session.add_all((tenant, editor))
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=editor.user_id)
    session.add(membership)
    await session.flush()
    session.add(MembershipRoleAssignment(membership_id=membership.membership_id, role="case_handler"))
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.flush()
    conversation = Conversation(tenant_id=tenant.tenant_id, case_id=case.case_id)
    session.add(conversation)
    await session.flush()
    session.add_all(
        (
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case.case_id,
                permission=Permission.DRAFT_EDIT.value,
            ),
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case.case_id,
                permission=Permission.CASE_RUN.value,
            ),
        )
    )
    template = DraftTemplateVersion(
        template_key=DEVELOPMENT_TEMPLATE_V1.template_key,
        version_no=DEVELOPMENT_TEMPLATE_V1.version,
        section_contract={
            "sections": [
                {
                    "key": item.key,
                    "ordinal": item.ordinal,
                    "heading_key": item.heading_key,
                    "required": item.required,
                }
                for item in DEVELOPMENT_TEMPLATE_V1.sections
            ]
        },
        rendering_config_ref=DEVELOPMENT_TEMPLATE_V1.rendering_config_ref,
        rendering_config_hash="a" * 64,
        lifecycle_status="active",
        created_by_id=editor.user_id,
    )
    session.add(template)
    await session.flush()
    basis = DraftBasisSnapshot(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        case_version=1,
        evidence_snapshot_hash="b" * 64,
        fact_evidence_count=0,
        policy_evidence_count=0,
        policy_applicability_signature="c" * 64,
        configuration_bundle_hash="d" * 64,
        prompt_bundle_ref="test-prompt",
        model_policy_ref="test-model-policy",
        snapshot_hash="e" * 64,
    )
    session.add(basis)
    await session.flush()
    document = canonicalize_draft(
        template_key=template.template_key,
        template_version=template.version_no,
        sections=tuple(
            CanonicalDraftSection(
                section_key=item.key,
                ordinal=item.ordinal,
                heading_key=item.heading_key,
                text=f"Original {item.key}.",
            )
            for item in DEVELOPMENT_TEMPLATE_V1.sections
        ),
    )
    draft = DraftVersion(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        conversation_id=conversation.conversation_id,
        version_no=1,
        origin="agent_generated",
        template_version_id=template.template_version_id,
        canonical_content=document.canonical_content,
        content_hash=document.content_hash,
        basis_snapshot_id=basis.snapshot_id,
        basis_snapshot_hash=basis.snapshot_hash,
        created_by_type="agent",
        creation_operation_id=uuid4(),
    )
    session.add(draft)
    await session.flush()
    session.add_all(
        DraftSection(
            tenant_id=tenant.tenant_id,
            draft_version_id=draft.draft_version_id,
            section_key=section.section_key,
            ordinal=section.ordinal,
            heading_key=section.heading_key,
            canonical_text=section.text,
            text_hash=canonical_section_hash(section),
            build_mode="generated",
        )
        for section in document.sections
    )
    session.add(
        DraftVersionState(
            draft_version_id=draft.draft_version_id,
            tenant_id=tenant.tenant_id,
            lifecycle_status="generated",
            state_version=1,
        )
    )
    await session.commit()
    authorization = AuthorizationService(SecurityRepository(session))
    actor = await authorization.resolve_human_actor(
        user_id=editor.user_id, tenant_id=tenant.tenant_id, correlation_id="manual-edit-test"
    )
    await session.commit()
    conversation_service = ConversationService(
        session,
        authorization,
        _Protector(),
        _Capabilities(),
    )
    return actor, draft, conversation, conversation_service


def _sections(*, suffix: str = "Edited") -> tuple[ManualSectionInput, ...]:
    return tuple(
        ManualSectionInput(
            section_key=section.key,
            heading_key=section.heading_key,
            text=f"{suffix} {section.key}.",
        )
        for section in DEVELOPMENT_TEMPLATE_V1.sections
    )


def _service(session: AsyncSession, conversation_service: ConversationService) -> ManualDraftEditService:
    return ManualDraftEditService(
        session,
        conversation_service=conversation_service,
        limits=ManualDraftEditLimits(
            max_total_characters=10_000,
            max_section_characters=1_000,
            configuration_ref="test-manual-edit-limits-v1",
        ),
    )


@pytest.mark.asyncio
async def test_human_edit_creates_new_version_with_parent_author_and_no_runtime_plaintext(
    session: AsyncSession,
) -> None:
    actor, base, conversation, conversation_service = await _seed_editable_draft(session)
    secret = "Edited opening body must stay only in Draft storage."
    inputs = list(_sections())
    inputs[0] = inputs[0].model_copy(update={"text": secret})

    accepted = await _service(session, conversation_service).save_and_start_validation(
        actor=actor,
        base_draft_version_id=base.draft_version_id,
        sections=inputs,
        base_content_hash=base.content_hash,
        client_request_id=uuid4(),
    )

    version = await session.get(DraftVersion, accepted.draft.draft_version_id)
    assert version is not None
    assert version.parent_version_id == base.draft_version_id
    assert version.created_by_type == "human"
    assert version.created_by_id == actor.user_id
    assert version.human_content_author_id == actor.user_id
    assert version.turn_id == accepted.accepted_turn.turn.turn_id
    assert version.run_id == accepted.accepted_turn.run.run_id
    assert accepted.accepted_turn.turn.turn_type == "manual_draft_validation"
    assert accepted.accepted_turn.message.message_type == "manual_draft_validation_reference"
    assert accepted.accepted_turn.outbox_event.event_type == "agent.run.requested"
    assert accepted.accepted_turn.run.plan is None
    persisted = list(
        await session.scalars(
            select(DraftSection).where(DraftSection.draft_version_id == version.draft_version_id)
        )
    )
    assert all(section.build_mode == "human_edited" for section in persisted)
    assert secret in version.canonical_content
    runtime_values = (
        accepted.accepted_turn.message.content_ciphertext,
        str(accepted.accepted_turn.run.plan),
        str(accepted.accepted_turn.outbox_event.__dict__),
    )
    assert all(secret not in value for value in runtime_values)
    assert conversation.conversation_id == version.conversation_id


@pytest.mark.asyncio
async def test_manual_edit_rejects_stale_noop_missing_sections_and_limit_without_writes(
    session: AsyncSession,
) -> None:
    actor, base, _, conversation_service = await _seed_editable_draft(session)
    service = _service(session, conversation_service)
    inputs = _sections()
    base_draft_version_id = base.draft_version_id
    base_content_hash = base.content_hash
    before = await session.scalar(select(func.count()).select_from(DraftVersion))
    await session.commit()

    with pytest.raises(ManualDraftEditError, match="stale"):
        await service.save_and_start_validation(
            actor=actor,
            base_draft_version_id=base_draft_version_id,
            sections=inputs,
            base_content_hash="f" * 64,
            client_request_id=uuid4(),
        )
    with pytest.raises(ManualDraftEditError, match="include every"):
        await service.save_and_start_validation(
            actor=actor,
            base_draft_version_id=base_draft_version_id,
            sections=inputs[:-1],
            base_content_hash=base_content_hash,
            client_request_id=uuid4(),
        )
    with pytest.raises(ManualDraftEditError, match="does not change"):
        await service.save_and_start_validation(
            actor=actor,
            base_draft_version_id=base_draft_version_id,
            sections=tuple(
                ManualSectionInput(
                    section_key=section.key,
                    heading_key=section.heading_key,
                    text=f"Original {section.key}.",
                )
                for section in DEVELOPMENT_TEMPLATE_V1.sections
            ),
            base_content_hash=base_content_hash,
            client_request_id=uuid4(),
        )
    limited = ManualDraftEditService(
        session,
        conversation_service=conversation_service,
        limits=ManualDraftEditLimits(10, 10, "test-small-limit-v1"),
    )
    with pytest.raises(ManualDraftEditError, match="content limit"):
        await limited.save_and_start_validation(
            actor=actor,
            base_draft_version_id=base_draft_version_id,
            sections=_sections(suffix="x" * 20),
            base_content_hash=base_content_hash,
            client_request_id=uuid4(),
        )
    assert await session.scalar(select(func.count()).select_from(DraftVersion)) == before
