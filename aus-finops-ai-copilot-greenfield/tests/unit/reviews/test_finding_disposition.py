from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.models.compliance import ComplianceFinding, ComplianceFindingDisposition
from apps.api.app.models.conversation import AgentRun, Conversation
from apps.api.app.models.draft_review import DraftReviewTask
from apps.api.app.models.security import ResourcePermissionGrant
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.compliance_service import ComplianceService
from apps.api.app.services.draft_review_service import DraftReviewError, DraftReviewService
from packages.schemas.agent_output_types import ComplianceAgentProposal, SemanticFindingProposal
from packages.schemas.agent_types import AgentName, AgentNodeId
from packages.schemas.compliance import (
    DeterministicComplianceResult,
    DraftReviewResolution,
    DraftReviewResolutionRequest,
    FindingSeverity,
)
from tests.unit.citations.support import seeded_draft
from tests.unit.reviews.test_draft_review_tasks import ReasonProtector, _opened_task, _reviewer


def _ruleset(*, finding_type: str, hard_block: bool = False) -> ComplianceRuleSet:
    return ComplianceRuleSet(
        ruleset_version="compliance-v1",
        finding_severity_floors={finding_type: FindingSeverity.HIGH},
        reviewable_finding_types=frozenset({finding_type}),
        hard_block_finding_types=frozenset({finding_type} if hard_block else ()),
        ruleset_hash="a" * 64,
    )


async def _restricted_evaluation(
    session: AsyncSession,
    *,
    finding_type: str,
    proposed_severity: FindingSeverity,
    hard_block: bool = False,
):
    context, tenant_id, draft_version_id, evidence_id = await seeded_draft(session)
    compliance_context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    proposal = ComplianceAgentProposal(
        draft_version_id=draft_version_id,
        semantic_finding_proposals=(
            SemanticFindingProposal(
                finding_type=finding_type,
                proposed_severity=proposed_severity.value,
                draft_section_id="opening",
                statement="Controlled finding statement.",
                evidence_ids=(evidence_id,),
                reason_code="CONTROLLED_FINDING",
                required_action="Controlled action.",
                suggested_wording=None,
            ),
        ),
        repairable=False,
        requires_human_review=True,
    )
    deterministic = DeterministicComplianceResult(
        draft_version_id=draft_version_id,
        ruleset_version="compliance-v1",
        result_hash="b" * 64,
        finding_refs=(),
        findings=(),
        hard_blocked=False,
    )
    evaluation = await ComplianceService(
        session, rulesets={"compliance-v1": _ruleset(finding_type=finding_type, hard_block=hard_block)}
    ).evaluate_candidate(
        trusted_context=compliance_context,
        proposal=proposal,
        deterministic_result=deterministic,
        operation_id=compliance_context.operation_id,
    )
    async with session.begin():
        run = await session.get(AgentRun, context.run_id)
        conversation = await session.get(Conversation, context.conversation_id)
        assert run is not None and conversation is not None
        run.started_at = datetime.now(UTC)
        run.checkpoint_thread_id = str(run.run_id)
        run.lease_owner = "worker-a"
        run.lease_expires_at = datetime.now(UTC) + timedelta(minutes=1)
        conversation.active_turn_id = context.turn_id
    return compliance_context, evaluation


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("finding_type", "proposed_severity", "hard_block"),
    (
        ("unsupported_claim", FindingSeverity.HIGH, False),
        ("policy_gap", FindingSeverity.HIGH, False),
        ("critical_review", FindingSeverity.CRITICAL, False),
        ("hard_block_review", FindingSeverity.HIGH, True),
    ),
)
async def test_protected_findings_do_not_open_review_tasks(
    session: AsyncSession,
    finding_type: str,
    proposed_severity: FindingSeverity,
    hard_block: bool,
) -> None:
    context, evaluation = await _restricted_evaluation(
        session,
        finding_type=finding_type,
        proposed_severity=proposed_severity,
        hard_block=hard_block,
    )
    service = DraftReviewService(session, reason_protector=ReasonProtector())
    operation_id = uuid4()

    with pytest.raises(DraftReviewError):
        await service.open_for_compliance(
            trusted_context=context.model_copy(update={"operation_id": operation_id}),
            evaluation_id=evaluation.evaluation_id,
            operation_id=operation_id,
        )

    count = await session.scalar(select(func.count()).select_from(DraftReviewTask))
    assert count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("finding_type", "severity", "hard_block"),
    (
        ("unsupported_claim", FindingSeverity.HIGH, False),
        ("policy_gap", FindingSeverity.HIGH, False),
        ("critical_review", FindingSeverity.CRITICAL, False),
        ("hard_block_review", FindingSeverity.HIGH, True),
    ),
)
async def test_protected_findings_cannot_be_disposed_even_if_a_task_is_injected(
    session: AsyncSession,
    finding_type: str,
    severity: FindingSeverity,
    hard_block: bool,
) -> None:
    tenant_id, case_id, _, task_id, evaluation = await _opened_task(session)
    task = await session.get(DraftReviewTask, task_id)
    assert task is not None
    await session.execute(
        update(ComplianceFinding)
        .where(ComplianceFinding.finding_id == task.domain_target_id)
        .values(
            finding_type=finding_type,
            final_severity=severity.value,
            is_blocking=True,
            is_reviewable=True,
            is_hard_block=hard_block,
        )
    )
    await session.commit()
    reviewer = await _reviewer(session, tenant_id=tenant_id, case_id=case_id)
    service = DraftReviewService(session, reason_protector=ReasonProtector())
    claimed = await service.claim(actor=reviewer, task_id=task_id, expected_task_version=1)

    with pytest.raises(DraftReviewError, match="not eligible"):
        await service.resolve(
            actor=reviewer,
            task_id=task_id,
            resolution=DraftReviewResolutionRequest(
                resolution=DraftReviewResolution.ACCEPT_REVIEWABLE_RISK,
                reason="Controlled disposition reason.",
                expected_task_version=claimed.state_version,
            ),
            client_request_id=uuid4(),
        )

    assert evaluation.evaluation_id is not None
    count = await session.scalar(select(func.count()).select_from(ComplianceFindingDisposition))
    assert count == 0


@pytest.mark.asyncio
async def test_only_scoped_human_compliance_reviewer_can_resolve(session: AsyncSession) -> None:
    tenant_id, case_id, _, task_id, _ = await _opened_task(session)
    assigned_reviewer = await _reviewer(session, tenant_id=tenant_id, case_id=case_id)
    unscoped_reviewer = await _reviewer(session, tenant_id=tenant_id, case_id=case_id)
    wrong_role = await _reviewer(
        session, tenant_id=tenant_id, case_id=case_id, role=HumanRole.CASE_HANDLER
    )
    await session.execute(
        delete(ResourcePermissionGrant).where(
            ResourcePermissionGrant.membership_id == unscoped_reviewer.membership_id
        )
    )
    await session.commit()
    service = DraftReviewService(session, reason_protector=ReasonProtector())
    claimed = await service.claim(actor=assigned_reviewer, task_id=task_id, expected_task_version=1)
    request = DraftReviewResolutionRequest(
        resolution=DraftReviewResolution.ACCEPT_REVIEWABLE_RISK,
        reason="Controlled disposition reason.",
        expected_task_version=claimed.state_version,
    )
    service_account = AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.SERVICE_ACCOUNT,
        user_id=None,
        tenant_id=tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="review-test",
    )

    for actor in (wrong_role, unscoped_reviewer, service_account):
        with pytest.raises(AuthorizationDenied):
            await service.resolve(
                actor=actor,
                task_id=task_id,
                resolution=request,
                client_request_id=uuid4(),
            )

    assert await session.scalar(select(func.count()).select_from(ComplianceFindingDisposition)) == 0


@pytest.mark.asyncio
async def test_finding_cannot_receive_a_second_terminal_disposition(session: AsyncSession) -> None:
    tenant_id, case_id, _, task_id, _ = await _opened_task(session)
    reviewer = await _reviewer(session, tenant_id=tenant_id, case_id=case_id)
    service = DraftReviewService(session, reason_protector=ReasonProtector())
    claimed = await service.claim(actor=reviewer, task_id=task_id, expected_task_version=1)
    request = DraftReviewResolutionRequest(
        resolution=DraftReviewResolution.ACCEPT_REVIEWABLE_RISK,
        reason="Controlled disposition reason.",
        expected_task_version=claimed.state_version,
    )

    await service.resolve(actor=reviewer, task_id=task_id, resolution=request, client_request_id=uuid4())
    with pytest.raises(DraftReviewError):
        await service.resolve(
            actor=reviewer,
            task_id=task_id,
            resolution=request.model_copy(update={"expected_task_version": claimed.state_version + 2}),
            client_request_id=uuid4(),
        )

    assert await session.scalar(select(func.count()).select_from(ComplianceFindingDisposition)) == 1
