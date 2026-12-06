from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.models.compliance import ComplianceFindingDisposition
from apps.api.app.models.conversation import (
    AgentRun,
    AgentRunStatus,
    Conversation,
    ConversationTurn,
    OutboxEvent,
    RunOperation,
    TurnStatus,
)
from apps.api.app.models.draft import DraftVersionState
from apps.api.app.models.draft_review import DraftReviewTask, DraftReviewTaskState
from apps.api.app.models.runtime import RunEvent
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    ReviewerAvailabilityState,
    TenantMembership,
    User,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor, HumanRole, ResourceType
from apps.api.app.services.compliance_service import ComplianceService
from apps.api.app.services.draft_review_service import DraftReviewService
from apps.api.app.services.run_lifecycle_service import (
    ClaimedRun,
    RunLeaseService,
    RunLifecycleService,
)
from packages.schemas.agent_output_types import ComplianceAgentProposal, SemanticFindingProposal
from packages.schemas.agent_types import AgentName, AgentNodeId
from packages.schemas.compliance import (
    DeterministicComplianceResult,
    DraftReviewResolution,
    DraftReviewResolutionRequest,
    FindingSeverity,
)
from tests.unit.citations.support import seeded_draft


class ReasonProtector:
    def protect(self, *, tenant_id: UUID, plaintext: str) -> str:
        return f"sealed:{tenant_id}:{len(plaintext)}"


def _ruleset() -> ComplianceRuleSet:
    return ComplianceRuleSet(
        ruleset_version="compliance-v1",
        finding_severity_floors={"unprofessional_wording": FindingSeverity.HIGH},
        reviewable_finding_types=frozenset({"unprofessional_wording"}),
        hard_block_finding_types=frozenset(),
        ruleset_hash="a" * 64,
    )


def _deterministic(draft_version_id: UUID) -> DeterministicComplianceResult:
    return DeterministicComplianceResult(
        draft_version_id=draft_version_id,
        ruleset_version="compliance-v1",
        result_hash="b" * 64,
        finding_refs=(),
        findings=(),
        hard_blocked=False,
    )


def _proposal(draft_version_id: UUID, evidence_id: UUID) -> ComplianceAgentProposal:
    return ComplianceAgentProposal(
        draft_version_id=draft_version_id,
        semantic_finding_proposals=(
            SemanticFindingProposal(
                finding_type="unprofessional_wording",
                proposed_severity="low",
                draft_section_id="opening",
                statement="Reviewable wording risk.",
                evidence_ids=(evidence_id,),
                reason_code="UNPROFESSIONAL_WORDING",
                required_action="Review the wording.",
                suggested_wording=None,
            ),
        ),
        repairable=False,
        requires_human_review=True,
    )


async def _opened_task(session: AsyncSession) -> tuple[UUID, UUID, UUID, UUID, object]:
    context, tenant_id, draft_version_id, evidence_id = await seeded_draft(session)
    compliance_context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    evaluation = await ComplianceService(session, rulesets={"compliance-v1": _ruleset()}).evaluate_candidate(
        trusted_context=compliance_context,
        proposal=_proposal(draft_version_id, evidence_id),
        deterministic_result=_deterministic(draft_version_id),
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
    interrupt_context = compliance_context.model_copy(update={"operation_id": uuid4()})
    interrupt = await DraftReviewService(session, reason_protector=ReasonProtector()).open_for_compliance(
        trusted_context=interrupt_context,
        evaluation_id=evaluation.evaluation_id,
        operation_id=interrupt_context.operation_id,
    )
    return tenant_id, context.case_id, context.run_id, interrupt.domain_task_id, evaluation


async def _reviewer(
    session: AsyncSession, *, tenant_id: UUID, case_id: UUID, role: HumanRole = HumanRole.COMPLIANCE_REVIEWER,
    available: bool = True,
) -> AuthorizedActor:
    user = User()
    session.add(user)
    await session.flush()
    membership = TenantMembership(tenant_id=tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add(
        MembershipRoleAssignment(membership_id=membership.membership_id, role=role.value)
    )
    if role is HumanRole.COMPLIANCE_REVIEWER:
        session.add(
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case_id,
                permission=Permission.COMPLIANCE_FINDING_RESOLVE.value,
            )
        )
        session.add(
            ReviewerAvailabilityState(
                membership_id=membership.membership_id,
                tenant_id=tenant_id,
                available_for_assignment=available,
            )
        )
    await session.commit()
    actor = await AuthorizationService(SecurityRepository(session)).resolve_human_actor(
        user_id=user.user_id, tenant_id=tenant_id, correlation_id="review-test"
    )
    await session.commit()
    return actor


@pytest.mark.asyncio
async def test_review_disposition_interrupts_and_resumes_same_run_without_raw_reason(
    session: AsyncSession,
) -> None:
    tenant_id, case_id, run_id, task_id, _ = await _opened_task(session)
    reviewer = await _reviewer(session, tenant_id=tenant_id, case_id=case_id)
    service = DraftReviewService(session, reason_protector=ReasonProtector())

    claimed_task = await service.claim(actor=reviewer, task_id=task_id, expected_task_version=1)
    assert claimed_task.status.value == "assigned"
    resolved = await service.resolve(
        actor=reviewer,
        task_id=task_id,
        resolution=DraftReviewResolutionRequest(
            resolution=DraftReviewResolution.ACCEPT_REVIEWABLE_RISK,
            reason="The reviewer accepts this bounded wording risk.",
            expected_task_version=claimed_task.state_version,
        ),
        client_request_id=uuid4(),
    )
    assert resolved == task_id

    run = await session.get(AgentRun, run_id)
    assert run is not None
    conversation = await session.get(Conversation, run.conversation_id)
    turn = await session.get(ConversationTurn, run.turn_id)
    task = await session.get(DraftReviewTask, task_id)
    task_state = await session.get(DraftReviewTaskState, task_id)
    state = await session.scalar(select(DraftVersionState))
    disposition = await session.scalar(select(ComplianceFindingDisposition))
    assert task is not None and task_state is not None and state is not None
    assert run.status == AgentRunStatus.QUEUED
    assert run.lease_owner is None and run.lease_expires_at is None
    assert run.checkpoint_thread_id == str(run_id)
    assert conversation is not None and conversation.active_turn_id == run.turn_id
    assert turn is not None and turn.status == TurnStatus.RUNNING
    assert task.assigned_to == reviewer.user_id
    assert task_state.status == "resolved"
    assert state.lifecycle_status == "passed"
    assert disposition is not None
    assert disposition.signed_reason_ciphertext.startswith("sealed:")
    assert "bounded wording risk" not in disposition.signed_reason_ciphertext
    assert await session.scalar(select(RunOperation).where(RunOperation.run_id == run_id)) is not None
    assert await session.scalar(select(OutboxEvent).where(OutboxEvent.event_type == "agent.run.resumed"))
    assert list(await session.scalars(select(RunEvent.event_type).order_by(RunEvent.event_id))) == [
        "human_review_required",
        "run_queued",
    ]
    await session.rollback()

    claimed_run = await RunLeaseService(session).claim(
        run_id=run_id,
        worker_id="worker-b",
        now=datetime.now(UTC),
        lease_duration=timedelta(seconds=30),
    )
    assert isinstance(claimed_run, ClaimedRun)
    resumed = await RunLifecycleService(session).mark_running(claimed_run=claimed_run)
    assert resumed.run_id == run_id
    assert resumed.checkpoint_thread_id == str(run_id)
    latest_run = await session.get(AgentRun, run_id)
    assert latest_run is not None and latest_run.status == AgentRunStatus.RUNNING


@pytest.mark.asyncio
async def test_only_available_compliance_reviewer_can_claim_or_resolve(session: AsyncSession) -> None:
    tenant_id, case_id, _, task_id, _ = await _opened_task(session)
    unavailable = await _reviewer(session, tenant_id=tenant_id, case_id=case_id, available=False)
    handler = await _reviewer(
        session, tenant_id=tenant_id, case_id=case_id, role=HumanRole.CASE_HANDLER
    )
    service = DraftReviewService(session, reason_protector=ReasonProtector())

    with pytest.raises(AuthorizationDenied, match="not available"):
        await service.claim(actor=unavailable, task_id=task_id, expected_task_version=1)
    with pytest.raises(AuthorizationDenied, match="Compliance Reviewer"):
        await service.claim(actor=handler, task_id=task_id, expected_task_version=1)


@pytest.mark.asyncio
async def test_revision_request_keeps_current_draft_blocked_from_approval(session: AsyncSession) -> None:
    tenant_id, case_id, _, task_id, _ = await _opened_task(session)
    reviewer = await _reviewer(session, tenant_id=tenant_id, case_id=case_id)
    service = DraftReviewService(session, reason_protector=ReasonProtector())
    claimed_task = await service.claim(actor=reviewer, task_id=task_id, expected_task_version=1)

    await service.resolve(
        actor=reviewer,
        task_id=task_id,
        resolution=DraftReviewResolutionRequest(
            resolution=DraftReviewResolution.REQUEST_REVISION,
            reason="The current Draft needs a controlled revision.",
            expected_task_version=claimed_task.state_version,
        ),
        client_request_id=uuid4(),
    )

    state = await session.scalar(select(DraftVersionState))
    disposition = await session.scalar(select(ComplianceFindingDisposition))
    assert state is not None and state.lifecycle_status == "requires_human_review"
    assert disposition is not None and disposition.decision == "rejected"


@pytest.mark.asyncio
async def test_cancelled_or_terminal_run_cannot_be_resumed_by_review_resolution(
    session: AsyncSession,
) -> None:
    tenant_id, case_id, run_id, task_id, _ = await _opened_task(session)
    reviewer = await _reviewer(session, tenant_id=tenant_id, case_id=case_id)
    service = DraftReviewService(session, reason_protector=ReasonProtector())
    claimed_task = await service.claim(actor=reviewer, task_id=task_id, expected_task_version=1)
    async with session.begin():
        run = await session.get(AgentRun, run_id)
        assert run is not None
        run.status = AgentRunStatus.CANCELLED
    with pytest.raises(Exception, match="not awaiting"):
        await service.resolve(
            actor=reviewer,
            task_id=task_id,
            resolution=DraftReviewResolutionRequest(
                resolution=DraftReviewResolution.ACCEPT_REVIEWABLE_RISK,
                reason="Rejected after cancellation.",
                expected_task_version=claimed_task.state_version,
            ),
            client_request_id=uuid4(),
        )
