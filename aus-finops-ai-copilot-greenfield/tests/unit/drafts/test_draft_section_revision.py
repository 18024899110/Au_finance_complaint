from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from apps.api.app.domain.drafts.policies import DEVELOPMENT_TEMPLATE_V1
from apps.api.app.models.draft import DraftTemplateVersion, DraftVersion
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.services.draft_service import DraftService, DraftValidationError
from packages.schemas.agent_output_types import DraftAgentProposal, DraftSectionProposal
from packages.schemas.agent_types import AgentName
from tests.unit.agent_harness.test_harness_services import _run_and_context


async def _seed_template(session) -> None:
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


async def _fact(session, *, tenant_id: UUID, case_id: UUID) -> EvidenceItem:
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
    *, evidence_id: UUID, base_draft_version_id: UUID | None = None, affected: tuple[str, ...]
) -> DraftAgentProposal:
    return DraftAgentProposal(
        base_draft_version_id=base_draft_version_id,
        affected_section_ids=affected,
        preserved_section_ids=tuple(
            section.key for section in DEVELOPMENT_TEMPLATE_V1.sections if section.key not in affected
        ),
        generated_sections=tuple(
            DraftSectionProposal(
                section_id=section_key,
                text=f"{section_key} response grounded in the Case.",
                citation_intents=(),
            )
            for section_key in affected
        ),
        required_evidence_ids=(evidence_id,),
        required_policy_evidence_ids=(),
        prohibited_commitment_codes=(),
    )


@pytest.mark.asyncio
async def test_revision_exactly_copies_preserved_sections_and_rejects_smuggled_replacement(session) -> None:
    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
        await _seed_template(session)
        evidence_id = (await _fact(session, tenant_id=tenant_id, case_id=context.case_id)).evidence_id

    service = DraftService(session)
    first = await service.create_from_agent(
        trusted_context=context,
        proposal=_proposal(
            evidence_id=evidence_id,
            affected=tuple(section.key for section in DEVELOPMENT_TEMPLATE_V1.sections),
        ),
        operation_id=context.operation_id,
    )
    revision_context = context.model_copy(update={"operation_id": uuid4()})
    revision = await service.create_from_agent(
        trusted_context=revision_context,
        proposal=_proposal(
            evidence_id=evidence_id,
            base_draft_version_id=first.draft_version_id,
            affected=("timeline", "outcome"),
        ),
        operation_id=revision_context.operation_id,
    )

    base_sections = {
        section.section_key: section
        for section in await service._repository.sections_for_draft(  # noqa: SLF001
            tenant_id=tenant_id, draft_version_id=first.draft_version_id
        )
    }
    revision_sections = {
        section.section_key: section
        for section in await service._repository.sections_for_draft(  # noqa: SLF001
            tenant_id=tenant_id, draft_version_id=revision.draft_version_id
        )
    }
    preserved = set(base_sections).difference({"timeline", "outcome"})
    assert all(
        revision_sections[key].canonical_text == base_sections[key].canonical_text
        and revision_sections[key].text_hash == base_sections[key].text_hash
        and revision_sections[key].source_parent_section_id == base_sections[key].section_id
        and revision_sections[key].build_mode == "copied"
        for key in preserved
    )
    assert all(revision_sections[key].build_mode == "generated" for key in ("timeline", "outcome"))
    await session.rollback()

    smuggled = _proposal(
        evidence_id=evidence_id,
        base_draft_version_id=first.draft_version_id,
        affected=("timeline", "outcome"),
    ).model_copy(
        update={
            "generated_sections": (
                DraftSectionProposal(
                    section_id="opening",
                    text="A model attempt to replace a preserved section.",
                    citation_intents=(),
                ),
                *_proposal(
                    evidence_id=evidence_id,
                    base_draft_version_id=first.draft_version_id,
                    affected=("timeline", "outcome"),
                ).generated_sections,
            )
        }
    )
    rejected_context = context.model_copy(update={"operation_id": uuid4()})
    with pytest.raises(DraftValidationError, match="each affected"):
        await service.create_from_agent(
            trusted_context=rejected_context,
            proposal=smuggled,
            operation_id=rejected_context.operation_id,
        )
    assert len(list(await session.scalars(select(DraftVersion)))) == 2
