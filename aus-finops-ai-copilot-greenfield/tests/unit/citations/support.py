"""Shared fixtures for Plan 06 Draft Citation service tests."""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.drafts.policies import DEVELOPMENT_TEMPLATE_V1
from apps.api.app.models.draft import DraftTemplateVersion
from apps.api.app.models.evidence import EvidenceItem, EvidenceSource, EvidenceSourceVersion
from apps.api.app.services.draft_service import DraftService
from packages.schemas.agent_output_types import DraftAgentProposal, DraftSectionProposal
from packages.schemas.agent_types import AgentName, TrustedRunContext
from tests.unit.agent_harness.test_harness_services import _run_and_context


async def seeded_draft(
    session: AsyncSession,
) -> tuple[TrustedRunContext, UUID, UUID, UUID]:
    """Create a Draft with distinct canonical sentences and one active fact Evidence item."""

    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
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
        source = EvidenceSource(
            tenant_id=tenant_id,
            case_id=context.case_id,
            source_kind="case_field",
            source_role="case_fact",
            lifecycle_status="active",
            created_by_type="system",
        )
        session.add(source)
        await session.flush()
        source_version = EvidenceSourceVersion(
            source_id=source.source_id,
            tenant_id=tenant_id,
            version_number=1,
            processing_status="ready",
        )
        session.add(source_version)
        await session.flush()
        source.current_source_version_id = source_version.source_version_id
        evidence = EvidenceItem(
            tenant_id=tenant_id,
            case_id=context.case_id,
            source_id=source.source_id,
            source_version_id=source_version.source_version_id,
            statement="The Case contains a supported fact.",
            claim_type="fact_claim",
            verification_status="verified",
            materiality="medium",
            locator={"field_name": "complaint_summary"},
            created_by_type="system",
            content_hash="f" * 64,
            version=1,
        )
        session.add(evidence)
        await session.flush()
        evidence_id = evidence.evidence_id

    proposal = DraftAgentProposal(
        base_draft_version_id=None,
        affected_section_ids=tuple(section.key for section in DEVELOPMENT_TEMPLATE_V1.sections),
        preserved_section_ids=(),
        generated_sections=tuple(
            DraftSectionProposal(
                section_id=section.key,
                text=f"Claim {section.key}.",
                citation_intents=(),
            )
            for section in DEVELOPMENT_TEMPLATE_V1.sections
        ),
        required_evidence_ids=(evidence_id,),
        required_policy_evidence_ids=(),
        prohibited_commitment_codes=(),
    )
    draft = await DraftService(session).create_from_agent(
        trusted_context=context,
        proposal=proposal,
        operation_id=context.operation_id,
    )
    return context, tenant_id, draft.draft_version_id, evidence_id
