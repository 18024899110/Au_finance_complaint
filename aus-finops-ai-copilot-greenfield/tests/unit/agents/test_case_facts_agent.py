from dataclasses import dataclass
from uuid import uuid4

import pytest

from packages.agents.case_facts import CaseFactsAgent
from packages.schemas.agent_output_types import (
    CaseFactsAgentOutput,
    FactScanManifest,
    FactsCoverageResult,
)
from packages.schemas.agent_types import AgentName, AgentNodeId, AgentResultStatus
from tests.unit.agent_harness.test_model_gateway import _request_and_context


@dataclass
class FactsLoop:
    output: CaseFactsAgentOutput
    allowed_tools: frozenset | None = None

    async def run(self, *, allowed_tools, **kwargs) -> CaseFactsAgentOutput:
        self.allowed_tools = allowed_tools
        return self.output


def _scan(context) -> FactScanManifest:
    return FactScanManifest(
        scan_id=uuid4(),
        tenant_id=context.tenant_id,
        case_id=context.case_id,
        run_id=context.run_id,
        mode="full",
        case_version=1,
        source_version_ids=(uuid4(),),
        source_manifest_hash="a" * 64,
        status="open",
        version=1,
    )


def _facts_context(ephemeral):
    return ephemeral.model_copy(
        update={
            "agent": AgentName.CASE_FACTS,
            "manifest": ephemeral.manifest.model_copy(update={"agent": AgentName.CASE_FACTS}),
        }
    )


@pytest.mark.asyncio
async def test_case_facts_requires_manifest_complete_coverage_before_completed_output() -> None:
    context, _, ephemeral = _request_and_context()
    context = context.model_copy(
        update={"agent": AgentName.CASE_FACTS, "node_id": AgentNodeId.CASE_FACTS}
    )
    scan = _scan(context)
    output = CaseFactsAgentOutput(
        proposal=None,
        coverage=FactsCoverageResult(
            scan_id=scan.scan_id,
            mode="full",
            source_manifest_hash=scan.source_manifest_hash,
            all_case_fields_scanned=True,
            scanned_source_version_ids=scan.source_version_ids,
            missing_source_version_ids=(),
            gap_codes=(),
        ),
        status=AgentResultStatus.COMPLETED,
    )
    loop = FactsLoop(output)
    result = await CaseFactsAgent(loop=loop).run(
        context=context, ephemeral_context=_facts_context(ephemeral), scan=scan
    )
    assert result == output
    assert loop.allowed_tools is not None


@pytest.mark.asyncio
async def test_case_facts_rejects_completed_output_with_missing_source_coverage() -> None:
    context, _, ephemeral = _request_and_context()
    context = context.model_copy(
        update={"agent": AgentName.CASE_FACTS, "node_id": AgentNodeId.CASE_FACTS}
    )
    scan = _scan(context).model_copy(update={"mode": "targeted"})
    output = CaseFactsAgentOutput(
        proposal=None,
        coverage=FactsCoverageResult(
            scan_id=scan.scan_id,
            mode="targeted",
            source_manifest_hash=scan.source_manifest_hash,
            all_case_fields_scanned=False,
            scanned_source_version_ids=(),
            missing_source_version_ids=scan.source_version_ids,
            gap_codes=("source_unavailable",),
        ),
        status=AgentResultStatus.COMPLETED,
    )
    with pytest.raises(ValueError, match="uncovered"):
        await CaseFactsAgent(loop=FactsLoop(output)).run(
            context=context,
            ephemeral_context=_facts_context(ephemeral),
            scan=scan,
        )
