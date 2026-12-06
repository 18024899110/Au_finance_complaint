from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.drafts.policies import DEVELOPMENT_TEMPLATE_V1
from apps.api.app.models.conversation import RunOperation
from apps.api.app.models.draft import (
    DraftSection,
    DraftTemplateVersion,
    DraftVersion,
    DraftVersionState,
)
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import HumanRole, ResourceType
from apps.api.app.services.draft_service import DraftService, DraftValidationError
from packages.schemas.agent_output_types import DraftAgentProposal, DraftSectionProposal
from packages.schemas.agent_types import AgentName
from tests.unit.agent_harness.test_harness_services import _run_and_context


async def _seed_template(session: AsyncSession) -> None:
    session.add(
        DraftTemplateVersion(
            template_key=DEVELOPMENT_TEMPLATE_V1.template_key,
            version_no=DEVELOPMENT_TEMPLATE_V1.version,
            section_contract={
                "sections": [
                    {
                        "key": section.key,
                        "ordinal": section.ordinal,
                        "heading_key": section.heading_key,
                        "required": section.required,
                    }
                    for section in DEVELOPMENT_TEMPLATE_V1.sections
                ]
            },
            rendering_config_ref=DEVELOPMENT_TEMPLATE_V1.rendering_config_ref,
            rendering_config_hash="d" * 64,
            lifecycle_status="active",
            created_by_id=uuid4(),
        )
    )


async def _fact(session: AsyncSession, *, tenant_id: UUID, case_id: UUID) -> EvidenceItem:
    item = EvidenceItem(
        tenant_id=tenant_id,
        case_id=case_id,
        source_id=uuid4(),
        source_version_id=uuid4(),
        statement="The customer made a complaint.",
        claim_type="fact_claim",
        verification_status="verified",
        materiality="medium",
        created_by_type="system",
        content_hash="f" * 64,
        version=1,
    )
    session.add(item)
    await session.flush()
    return item


def _proposal(
    *,
    evidence_id: UUID,
    base_draft_version_id: UUID | None = None,
    affected: tuple[str, ...] | None = None,
    prohibited: tuple[str, ...] = (),
) -> DraftAgentProposal:
    affected_ids = affected or tuple(section.key for section in DEVELOPMENT_TEMPLATE_V1.sections)
    return DraftAgentProposal(
        base_draft_version_id=base_draft_version_id,
        affected_section_ids=affected_ids,
        preserved_section_ids=tuple(
            section.key for section in DEVELOPMENT_TEMPLATE_V1.sections if section.key not in affected_ids
        ),
        generated_sections=tuple(
            DraftSectionProposal(
                section_id=section_id,
                text=f"{section_id} response grounded in the Case.",
                citation_intents=(),
            )
            for section_id in affected_ids
        ),
        required_evidence_ids=(evidence_id,),
        required_policy_evidence_ids=(),
        prohibited_commitment_codes=prohibited,
    )


@pytest.mark.asyncio
async def test_create_agent_draft_is_immutable_complete_and_operation_replay_safe(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
        await _seed_template(session)
        fact = await _fact(session, tenant_id=tenant_id, case_id=context.case_id)
        fact_id = fact.evidence_id

    service = DraftService(session)
    first = await service.create_from_agent(
        trusted_context=context, proposal=_proposal(evidence_id=fact_id), operation_id=context.operation_id
    )
    replay = await service.create_from_agent(
        trusted_context=context, proposal=_proposal(evidence_id=fact_id), operation_id=context.operation_id
    )

    assert replay == first
    versions = list(await session.scalars(select(DraftVersion)))
    sections = list(await session.scalars(select(DraftSection).order_by(DraftSection.ordinal)))
    states = list(await session.scalars(select(DraftVersionState)))
    operations = list(await session.scalars(select(RunOperation)))
    assert [(item.version_no, item.origin) for item in versions] == [(1, "agent_generated")]
    assert [item.section_key for item in sections] == [
        item.key for item in DEVELOPMENT_TEMPLATE_V1.sections
    ]
    assert states[0].lifecycle_status == "generated"
    assert states[0].state_version == 1
    assert [(item.node_id, item.result_id) for item in operations] == [
        ("draft", first.draft_version_id)
    ]

    versions[0].canonical_content = "attempted mutation"
    with pytest.raises(ValueError, match="immutable"):
        await session.flush()
    await session.rollback()


@pytest.mark.asyncio
async def test_revision_copies_unaffected_sections_exactly(session: AsyncSession) -> None:
    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
        await _seed_template(session)
        fact = await _fact(session, tenant_id=tenant_id, case_id=context.case_id)
        fact_id = fact.evidence_id

    service = DraftService(session)
    first = await service.create_from_agent(
        trusted_context=context, proposal=_proposal(evidence_id=fact_id), operation_id=context.operation_id
    )
    revised_context = context.model_copy(update={"operation_id": uuid4()})
    revised = await service.create_from_agent(
        trusted_context=revised_context,
        proposal=_proposal(
            evidence_id=fact_id,
            base_draft_version_id=first.draft_version_id,
            affected=("outcome",),
        ),
        operation_id=revised_context.operation_id,
    )

    old_sections = {
        item.section_key: item
        for item in await session.scalars(
            select(DraftSection).where(DraftSection.draft_version_id == first.draft_version_id)
        )
    }
    new_sections = {
        item.section_key: item
        for item in await session.scalars(
            select(DraftSection).where(DraftSection.draft_version_id == revised.draft_version_id)
        )
    }
    assert revised.version_no == 2
    assert new_sections["outcome"].build_mode == "generated"
    assert new_sections["opening"].build_mode == "copied"
    assert new_sections["opening"].canonical_text == old_sections["opening"].canonical_text
    assert new_sections["opening"].source_parent_section_id == old_sections["opening"].section_id


@pytest.mark.asyncio
async def test_creation_rejects_missing_basis_evidence_and_prohibited_commitment(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
        await _seed_template(session)
        fact = await _fact(session, tenant_id=tenant_id, case_id=context.case_id)
        fact_id = fact.evidence_id

    service = DraftService(session)
    with pytest.raises(DraftValidationError, match="not active"):
        await service.create_from_agent(
            trusted_context=context,
            proposal=_proposal(evidence_id=uuid4()),
            operation_id=context.operation_id,
        )
    prohibited = _proposal(
        evidence_id=fact_id, prohibited=("refund_guarantee",)
    ).model_copy(
        update={
            "generated_sections": tuple(
                DraftSectionProposal(
                    section_id=section.key,
                    text="We guarantee a refund for the customer.",
                    citation_intents=(),
                )
                for section in DEVELOPMENT_TEMPLATE_V1.sections
            )
        }
    )
    with pytest.raises(DraftValidationError, match="prohibited commitment"):
        await service.create_from_agent(
            trusted_context=context, proposal=prohibited, operation_id=context.operation_id
        )
    assert not list(await session.scalars(select(DraftVersion)))


@pytest.mark.asyncio
async def test_policy_grounded_draft_requires_a_trusted_plan04_applicability_signature(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
        await _seed_template(session)
        fact = await _fact(session, tenant_id=tenant_id, case_id=context.case_id)
        policy = EvidenceItem(
            tenant_id=tenant_id,
            case_id=context.case_id,
            source_id=uuid4(),
            source_version_id=uuid4(),
            statement="A policy rule applies.",
            claim_type="policy_rule",
            verification_status="verified",
            materiality="high",
            created_by_type="system",
            content_hash="p" * 64,
            version=1,
        )
        session.add(policy)
        await session.flush()
        fact_id = fact.evidence_id
        policy_id = policy.evidence_id

    proposal = _proposal(evidence_id=fact_id).model_copy(
        update={"required_policy_evidence_ids": (policy_id,)}
    )
    with pytest.raises(DraftValidationError, match="trusted policy applicability"):
        await DraftService(session).create_from_agent(
            trusted_context=context, proposal=proposal, operation_id=context.operation_id
        )
    assert not list(await session.scalars(select(DraftVersion)))


@pytest.mark.asyncio
async def test_read_requires_tenant_case_draft_permission_and_returns_controlled_content(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
        await _seed_template(session)
        fact = await _fact(session, tenant_id=tenant_id, case_id=context.case_id)
        fact_id = fact.evidence_id

    service = DraftService(session)
    created = await service.create_from_agent(
        trusted_context=context, proposal=_proposal(evidence_id=fact_id), operation_id=context.operation_id
    )
    user = User()
    session.add(user)
    await session.flush()
    membership = TenantMembership(tenant_id=tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add_all(
        (
            MembershipRoleAssignment(
                membership_id=membership.membership_id, role=HumanRole.CASE_HANDLER.value
            ),
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=context.case_id,
                permission=Permission.DRAFT_READ.value,
            ),
        )
    )
    await session.commit()
    actor = await AuthorizationService(SecurityRepository(session)).resolve_human_actor(
        user_id=user.user_id, tenant_id=tenant_id, correlation_id="draft-read"
    )

    view = await service.get_version(actor=actor, draft_version_id=created.draft_version_id)

    assert view.version == created
    assert len(view.sections) == len(DEVELOPMENT_TEMPLATE_V1.sections)
    assert not view.capabilities.can_copy
    assert view.capabilities.denial_reason_codes == ("approval_eligibility_not_evaluated",)
