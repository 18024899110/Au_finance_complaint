from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.services.deterministic_compliance_service import (
    DeterministicComplianceScopeError,
    DeterministicComplianceService,
)
from packages.schemas.agent_types import AgentName, AgentNodeId
from tests.unit.citations.support import seeded_draft


def _ruleset() -> ComplianceRuleSet:
    return ComplianceRuleSet(
        ruleset_version="compliance-v1",
        finding_severity_floors={},
        reviewable_finding_types=frozenset(),
        hard_block_finding_types=frozenset(),
        ruleset_hash="c" * 64,
    )


@pytest.mark.asyncio
async def test_scope_mismatch_is_rejected_before_any_semantic_path(session: AsyncSession) -> None:
    context, _, draft_version_id, _ = await seeded_draft(session)
    service = DeterministicComplianceService(session, rulesets={"compliance-v1": _ruleset()})
    wrong_agent = context.model_copy(update={"operation_id": uuid4()})

    with pytest.raises(DeterministicComplianceScopeError, match="only Compliance"):
        await service.evaluate(
            trusted_context=wrong_agent,
            draft_version_id=draft_version_id,
            ruleset_version="compliance-v1",
            operation_id=wrong_agent.operation_id,
        )


@pytest.mark.asyncio
async def test_operation_or_draft_scope_mismatch_is_rejected(session: AsyncSession) -> None:
    context, _, draft_version_id, _ = await seeded_draft(session)
    compliance_context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    service = DeterministicComplianceService(session, rulesets={"compliance-v1": _ruleset()})

    with pytest.raises(DeterministicComplianceScopeError, match="operation ID"):
        await service.evaluate(
            trusted_context=compliance_context,
            draft_version_id=draft_version_id,
            ruleset_version="compliance-v1",
            operation_id=uuid4(),
        )
    with pytest.raises(DeterministicComplianceScopeError, match="outside the trusted"):
        await service.evaluate(
            trusted_context=compliance_context,
            draft_version_id=uuid4(),
            ruleset_version="compliance-v1",
            operation_id=compliance_context.operation_id,
        )


@pytest.mark.asyncio
async def test_unknown_ruleset_returns_stable_fail_closed_result(session: AsyncSession) -> None:
    context, _, draft_version_id, _ = await seeded_draft(session)
    compliance_context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    service = DeterministicComplianceService(session, rulesets={})

    result = await service.evaluate(
        trusted_context=compliance_context,
        draft_version_id=draft_version_id,
        ruleset_version="unknown-ruleset",
        operation_id=compliance_context.operation_id,
    )

    assert result.hard_blocked is True
    assert len(result.finding_refs) == 1
