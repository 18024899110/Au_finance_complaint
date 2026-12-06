"""Plan 06 Worker adapters use API domain services without gaining repository authority."""

from __future__ import annotations

import inspect
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app import models  # noqa: F401
from apps.api.app.db.base import Base
from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.domain.drafts.policies import DEVELOPMENT_TEMPLATE_V1
from apps.api.app.models.compliance import ComplianceEvaluation
from apps.api.app.models.draft import DraftTemplateVersion, DraftVersion
from apps.api.app.models.evidence import DraftCitation, EvidenceItem
from apps.worker.worker.agent.plan06_domain_ports import (
    LocalPlan06DomainServiceBoundary,
    Plan06ComplianceDomainAdapter,
    Plan06DomainConfiguration,
    Plan06DraftDomainAdapter,
)
from packages.schemas.agent_output_types import (
    ComplianceAgentProposal,
    DraftAgentProposal,
    DraftCitationIntent,
    DraftSectionProposal,
)
from packages.schemas.agent_types import (
    AgentDomainResultRef,
    AgentName,
    AgentNodeId,
    AgentRuntimeConfigurationRef,
    TrustedRunContext,
)
from tests.unit.agent_harness.test_harness_services import _run_and_context


class RecordingBoundary:
    def __init__(self) -> None:
        self.draft_call: tuple[TrustedRunContext, DraftAgentProposal, UUID] | None = None
        self.compliance_call: tuple[TrustedRunContext, ComplianceAgentProposal, UUID] | None = None

    async def create_draft_candidate(
        self, *, context: TrustedRunContext, proposal: DraftAgentProposal, operation_id: UUID
    ) -> AgentDomainResultRef:
        self.draft_call = (context, proposal, operation_id)
        return AgentDomainResultRef(
            result_type="draft_version", result_id=uuid4(), result_version=1, content_hash="a" * 64
        )

    async def evaluate_compliance_candidate(
        self, *, context: TrustedRunContext, proposal: ComplianceAgentProposal, operation_id: UUID
    ) -> AgentDomainResultRef:
        self.compliance_call = (context, proposal, operation_id)
        return AgentDomainResultRef(
            result_type="compliance_evaluation",
            result_id=uuid4(),
            result_version=2,
            content_hash="b" * 64,
        )


def _configuration() -> Plan06DomainConfiguration:
    ruleset = ComplianceRuleSet(
        ruleset_version="compliance-v1",
        finding_severity_floors={},
        reviewable_finding_types=frozenset(),
        hard_block_finding_types=frozenset(),
        ruleset_hash="c" * 64,
    )
    return Plan06DomainConfiguration(rulesets={ruleset.ruleset_version: ruleset})


def _draft_proposal(evidence_id: UUID) -> DraftAgentProposal:
    sections = tuple(
        DraftSectionProposal(
            section_id=section.key,
            text=f"Claim {section.key}.",
            citation_intents=(
                DraftCitationIntent(
                    claim_text=f"Claim {section.key}.",
                    evidence_ids=(evidence_id,),
                    policy_evidence_ids=(),
                ),
            ),
        )
        for section in DEVELOPMENT_TEMPLATE_V1.sections
    )
    return DraftAgentProposal(
        base_draft_version_id=None,
        affected_section_ids=tuple(section.section_id for section in sections),
        preserved_section_ids=(),
        generated_sections=sections,
        required_evidence_ids=(evidence_id,),
        required_policy_evidence_ids=(),
        prohibited_commitment_codes=(),
    )


def _repair_proposal(*, evidence_id: UUID, base_draft_version_id: UUID, repair_round: int) -> DraftAgentProposal:
    section_id = "outcome"
    text = f"Claim {section_id} repair {repair_round}."
    return DraftAgentProposal(
        base_draft_version_id=base_draft_version_id,
        affected_section_ids=(section_id,),
        preserved_section_ids=tuple(
            section.key for section in DEVELOPMENT_TEMPLATE_V1.sections if section.key != section_id
        ),
        generated_sections=(
            DraftSectionProposal(
                section_id=section_id,
                text=text,
                citation_intents=(
                    DraftCitationIntent(
                        claim_text=text,
                        evidence_ids=(evidence_id,),
                        policy_evidence_ids=(),
                    ),
                ),
            ),
        ),
        required_evidence_ids=(evidence_id,),
        required_policy_evidence_ids=(),
        prohibited_commitment_codes=(),
    )


async def _seed(factory: async_sessionmaker[AsyncSession]) -> tuple[TrustedRunContext, UUID]:
    async with factory() as session, session.begin():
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
        evidence = EvidenceItem(
            tenant_id=tenant_id,
            case_id=context.case_id,
            source_id=uuid4(),
            source_version_id=uuid4(),
            statement="The Case contains a supported fact.",
            claim_type="fact_claim",
            verification_status="verified",
            materiality="medium",
            locator={"field_name": "complaint_summary"},
            created_by_type="system",
            content_hash="e" * 64,
            version=1,
        )
        session.add(evidence)
        await session.flush()
        return context, evidence.evidence_id


@pytest.mark.asyncio
async def test_adapters_forward_only_trusted_scope_and_return_references() -> None:
    boundary = RecordingBoundary()
    draft_port = Plan06DraftDomainAdapter(boundary)
    compliance_port = Plan06ComplianceDomainAdapter(boundary)
    context = TrustedRunContext(
        tenant_id=uuid4(),
        case_id=uuid4(),
        conversation_id=uuid4(),
        turn_id=uuid4(),
        run_id=uuid4(),
        triggering_actor_id=uuid4(),
        agent=AgentName.DRAFT,
        node_id=AgentNodeId.DRAFT,
        operation_id=uuid4(),
        runtime_configuration=AgentRuntimeConfigurationRef(
            graph_configuration_id=uuid4(),
            prompt_bundle_id=uuid4(),
            model_policy_id=uuid4(),
            budget_policy_id=uuid4(),
            context_policy_id=uuid4(),
            tool_policy_id=uuid4(),
            capability_activation_id=uuid4(),
            bundle_hash="f" * 64,
        ),
    )
    proposal = _draft_proposal(uuid4())

    result = await draft_port.create_candidate(
        context=context, proposal=proposal, operation_id=context.operation_id
    )

    assert result.result_type == "draft_version"
    assert boundary.draft_call == (context, proposal, context.operation_id)
    compliance_context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    compliance_proposal = ComplianceAgentProposal(
        draft_version_id=result.result_id,
        semantic_finding_proposals=(),
        repairable=False,
        requires_human_review=False,
    )
    compliance = await compliance_port.evaluate_candidate(
        context=compliance_context,
        proposal=compliance_proposal,
        operation_id=compliance_context.operation_id,
    )
    assert compliance.result_type == "compliance_evaluation"
    assert boundary.compliance_call == (
        compliance_context,
        compliance_proposal,
        compliance_context.operation_id,
    )


@pytest.mark.asyncio
async def test_local_boundary_materializes_draft_citations_and_compliance_once(tmp_path: Path) -> None:
    database_path = tmp_path / "plan06-domain-ports.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        context, evidence_id = await _seed(factory)
        boundary = LocalPlan06DomainServiceBoundary(session_factory=factory, configuration=_configuration())
        draft_port = Plan06DraftDomainAdapter(boundary)
        proposal = _draft_proposal(evidence_id)

        first = await draft_port.create_candidate(
            context=context, proposal=proposal, operation_id=context.operation_id
        )
        replay = await draft_port.create_candidate(
            context=context, proposal=proposal, operation_id=context.operation_id
        )

        assert replay == first
        compliance_context = context.model_copy(
            update={
                "agent": AgentName.COMPLIANCE,
                "node_id": AgentNodeId.COMPLIANCE,
                "operation_id": uuid4(),
            }
        )
        compliance_port = Plan06ComplianceDomainAdapter(boundary)
        compliance_proposal = ComplianceAgentProposal(
            draft_version_id=first.result_id,
            semantic_finding_proposals=(),
            repairable=False,
            requires_human_review=False,
        )
        evaluation = await compliance_port.evaluate_candidate(
            context=compliance_context,
            proposal=compliance_proposal,
            operation_id=compliance_context.operation_id,
        )
        evaluation_replay = await compliance_port.evaluate_candidate(
            context=compliance_context,
            proposal=compliance_proposal,
            operation_id=compliance_context.operation_id,
        )

        assert evaluation_replay == evaluation
        async with factory() as session:
            assert await session.scalar(select(func.count(DraftVersion.draft_version_id))) == 1
            assert await session.scalar(select(func.count(DraftCitation.citation_id))) == 7
            assert await session.scalar(select(func.count(ComplianceEvaluation.evaluation_id))) == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_two_repairs_rebind_copied_citations_and_run_compliance_each_round(tmp_path: Path) -> None:
    database_path = tmp_path / "plan06-repairs.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        context, evidence_id = await _seed(factory)
        boundary = LocalPlan06DomainServiceBoundary(session_factory=factory, configuration=_configuration())
        draft_port = Plan06DraftDomainAdapter(boundary)
        compliance_port = Plan06ComplianceDomainAdapter(boundary)
        draft = await draft_port.create_candidate(
            context=context,
            proposal=_draft_proposal(evidence_id),
            operation_id=context.operation_id,
        )
        initial_compliance_context = context.model_copy(
            update={
                "agent": AgentName.COMPLIANCE,
                "node_id": AgentNodeId.COMPLIANCE,
                "operation_id": uuid4(),
            }
        )
        await compliance_port.evaluate_candidate(
            context=initial_compliance_context,
            proposal=ComplianceAgentProposal(
                draft_version_id=draft.result_id,
                semantic_finding_proposals=(),
                repairable=True,
                requires_human_review=False,
            ),
            operation_id=initial_compliance_context.operation_id,
        )
        for repair_round in (1, 2):
            draft_context = context.model_copy(update={"operation_id": uuid4()})
            draft = await draft_port.create_candidate(
                context=draft_context,
                proposal=_repair_proposal(
                    evidence_id=evidence_id,
                    base_draft_version_id=draft.result_id,
                    repair_round=repair_round,
                ),
                operation_id=draft_context.operation_id,
            )
            compliance_context = draft_context.model_copy(
                update={
                    "agent": AgentName.COMPLIANCE,
                    "node_id": AgentNodeId.COMPLIANCE,
                    "operation_id": uuid4(),
                }
            )
            evaluation = await compliance_port.evaluate_candidate(
                context=compliance_context,
                proposal=ComplianceAgentProposal(
                    draft_version_id=draft.result_id,
                    semantic_finding_proposals=(),
                    repairable=True,
                    requires_human_review=False,
                ),
                operation_id=compliance_context.operation_id,
            )
            assert evaluation.result_type == "compliance_evaluation"
        async with factory() as session:
            assert await session.scalar(select(func.count(DraftVersion.draft_version_id))) == 3
            assert await session.scalar(select(func.count(DraftCitation.citation_id))) == 21
            assert await session.scalar(select(func.count(ComplianceEvaluation.evaluation_id))) == 3
    finally:
        await engine.dispose()


def test_worker_adapter_contains_no_repository_write_path() -> None:
    source = inspect.getsource(LocalPlan06DomainServiceBoundary)
    assert "Repository" not in source
