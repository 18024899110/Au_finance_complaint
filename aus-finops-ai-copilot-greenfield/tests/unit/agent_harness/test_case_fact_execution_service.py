from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest

from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.case_fact_execution_service import CaseFactsExecutionService
from apps.api.app.services.evidence_service import EvidenceApplicationResult
from packages.schemas.agent_output_types import (
    CaseFactsAgentOutput,
    FactScanManifest,
    FactsCoverageResult,
)
from packages.schemas.agent_types import AgentName, AgentNodeId, AgentResultStatus
from packages.schemas.context_types import ContextManifestRef, EphemeralAgentContext
from packages.schemas.evidence_types import (
    EvidenceClaimType,
    EvidenceLocator,
    Materiality,
    ProposedEvidenceChangeSet,
    ProposedEvidenceItem,
    VerificationStatus,
)


@dataclass
class FakeScans:
    scan: FactScanManifest
    events: list[str]

    async def open_scan(self, **_: object) -> FactScanManifest:
        self.events.append("open")
        return self.scan

    async def complete_scan(self, *, coverage: FactsCoverageResult, **_: object) -> FactScanManifest:
        self.events.append("complete")
        return self.scan.model_copy(update={"status": "completed", "version": self.scan.version + 1})

    async def cancel_scan(self, **_: object) -> FactScanManifest:
        self.events.append("cancel")
        return self.scan.model_copy(update={"status": "cancelled", "version": self.scan.version + 1})


@dataclass
class FakeEvidence:
    events: list[str]

    async def apply_agent_proposal(self, **_: object) -> EvidenceApplicationResult:
        self.events.append("evidence")
        return EvidenceApplicationResult(evidence_ids=(uuid4(),))


class FakeNode:
    def __init__(self, output: CaseFactsAgentOutput) -> None:
        self.output = output

    async def run(self, **_: object) -> CaseFactsAgentOutput:
        return self.output


def _context() -> tuple[object, EphemeralAgentContext]:
    config = {
        "graph_configuration_id": uuid4(),
        "prompt_bundle_id": uuid4(),
        "model_policy_id": uuid4(),
        "budget_policy_id": uuid4(),
        "context_policy_id": uuid4(),
        "tool_policy_id": uuid4(),
        "capability_activation_id": uuid4(),
        "bundle_hash": "a" * 64,
    }
    from packages.schemas.agent_types import AgentRuntimeConfigurationRef, TrustedRunContext

    runtime = AgentRuntimeConfigurationRef(**config)
    context = TrustedRunContext(
        tenant_id=uuid4(),
        case_id=uuid4(),
        conversation_id=uuid4(),
        turn_id=uuid4(),
        run_id=uuid4(),
        triggering_actor_id=uuid4(),
        agent=AgentName.CASE_FACTS,
        node_id=AgentNodeId.CASE_FACTS,
        operation_id=uuid4(),
        runtime_configuration=runtime,
    )
    manifest = ContextManifestRef(
        context_manifest_id=uuid4(),
        agent=AgentName.CASE_FACTS,
        prompt_bundle_id=runtime.prompt_bundle_id,
        context_policy_id=runtime.context_policy_id,
        tokenizer_version="test",
        reference_count=0,
        token_count=0,
        manifest_hash="b" * 64,
    )
    return context, EphemeralAgentContext(agent=AgentName.CASE_FACTS, sections=(), total_tokens=0, manifest=manifest)


def _scan(context: object) -> FactScanManifest:
    return FactScanManifest(
        scan_id=uuid4(),
        tenant_id=context.tenant_id,  # type: ignore[attr-defined]
        case_id=context.case_id,  # type: ignore[attr-defined]
        run_id=context.run_id,  # type: ignore[attr-defined]
        mode="full",
        case_version=1,
        source_version_ids=(uuid4(),),
        source_manifest_hash="c" * 64,
        status="open",
        version=1,
    )


def _proposal() -> ProposedEvidenceChangeSet:
    source_id, source_version_id = uuid4(), uuid4()
    return ProposedEvidenceChangeSet(
        schema_version="1",
        proposal_id=uuid4(),
        items=(
            ProposedEvidenceItem(
                client_ref="fact-1",
                source_id=source_id,
                source_version_id=source_version_id,
                statement="The account was charged a fee.",
                claim_type=EvidenceClaimType.FACT_CLAIM,
                verification_status_proposal=VerificationStatus.UNVERIFIED,
                materiality_proposal=Materiality.MEDIUM,
                locator=EvidenceLocator(page_number=1),
            ),
        ),
    )


def _output(scan: FactScanManifest, status: AgentResultStatus, proposal: ProposedEvidenceChangeSet | None) -> CaseFactsAgentOutput:
    return CaseFactsAgentOutput(
        proposal=proposal,
        coverage=FactsCoverageResult(
            scan_id=scan.scan_id,
            mode=scan.mode,
            source_manifest_hash=scan.source_manifest_hash,
            all_case_fields_scanned=True,
            scanned_source_version_ids=scan.source_version_ids,
            missing_source_version_ids=(),
            gap_codes=(),
        ),
        status=status,
    )


def _actor(tenant_id: UUID) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.AGENT,
        user_id=None,
        tenant_id=tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="test",
    )


@pytest.mark.asyncio
async def test_case_facts_applies_evidence_before_scan_completion() -> None:
    context, ephemeral = _context()
    scan = _scan(context)
    events: list[str] = []
    scans = FakeScans(scan, events)
    result = await CaseFactsExecutionService(
        scan_service=scans,  # type: ignore[arg-type]
        evidence_service=FakeEvidence(events),  # type: ignore[arg-type]
        agent_actor=_actor(context.tenant_id),  # type: ignore[attr-defined]
        node=FakeNode(_output(scan, AgentResultStatus.COMPLETED, _proposal())),
    ).execute(context=context, ephemeral_context=ephemeral, mode="full", expected_case_version=1)

    assert result.status is AgentResultStatus.COMPLETED
    assert result.evidence_ids
    assert events == ["open", "evidence", "complete"]


@pytest.mark.asyncio
async def test_case_facts_does_not_materialize_a_noncompleted_proposal() -> None:
    context, ephemeral = _context()
    scan = _scan(context)
    events: list[str] = []
    with pytest.raises(ValueError, match="non-completed"):
        await CaseFactsExecutionService(
            scan_service=FakeScans(scan, events),  # type: ignore[arg-type]
            evidence_service=FakeEvidence(events),  # type: ignore[arg-type]
            agent_actor=_actor(context.tenant_id),  # type: ignore[attr-defined]
            node=FakeNode(_output(scan, AgentResultStatus.GAP, _proposal())),
        ).execute(context=context, ephemeral_context=ephemeral, mode="full", expected_case_version=1)
    assert events == ["open"]


@pytest.mark.asyncio
async def test_case_facts_cancel_uses_scan_version_cas_boundary() -> None:
    context, _ = _context()
    scan = _scan(context)
    events: list[str] = []
    cancelled = await CaseFactsExecutionService(
        scan_service=FakeScans(scan, events),  # type: ignore[arg-type]
        evidence_service=FakeEvidence(events),  # type: ignore[arg-type]
        agent_actor=_actor(context.tenant_id),  # type: ignore[attr-defined]
        node=FakeNode(_output(scan, AgentResultStatus.CANCELLED, None)),
    ).cancel(context=context, scan=scan)
    assert cancelled.status == "cancelled"
    assert events == ["cancel"]
