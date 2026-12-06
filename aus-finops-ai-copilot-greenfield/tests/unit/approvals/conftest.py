"""Shared fixtures for business-specific immutable Draft approval tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.models.compliance import ComplianceEvaluation
from apps.api.app.models.conversation import AgentRun, Conversation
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
from apps.api.app.security.types import AuthorizedActor, HumanRole, ResourceType
from apps.api.app.services.compliance_service import ComplianceService
from packages.schemas.agent_output_types import ComplianceAgentProposal
from packages.schemas.agent_types import AgentName, AgentNodeId
from packages.schemas.compliance import DeterministicComplianceResult
from tests.unit.citations.support import seeded_draft


class ReasonProtector:
    """Deterministic test double for the approved reviewer-reason protection boundary."""

    def protect(self, *, tenant_id: UUID, plaintext: str) -> str:
        return f"sealed:{tenant_id}:{len(plaintext)}"


@dataclass(frozen=True, slots=True)
class ApprovalReadyDraft:
    tenant_id: UUID
    case_id: UUID
    conversation_id: UUID
    turn_id: UUID
    run_id: UUID
    draft_version_id: UUID
    content_hash: str
    compliance_evaluation_id: UUID
    basis_snapshot_hash: str


def _passed_ruleset() -> ComplianceRuleSet:
    return ComplianceRuleSet(
        ruleset_version="approval-test-v1",
        finding_severity_floors={},
        reviewable_finding_types=frozenset(),
        hard_block_finding_types=frozenset(),
        ruleset_hash="a" * 64,
    )


@pytest.fixture
async def approval_ready_draft(session: AsyncSession) -> ApprovalReadyDraft:
    """Persist an exact, current Draft with a full passed Compliance evaluation."""

    context, tenant_id, draft_version_id, _ = await seeded_draft(session)
    evaluation_context = context.model_copy(
        update={
            "agent": AgentName.COMPLIANCE,
            "node_id": AgentNodeId.COMPLIANCE,
            "operation_id": uuid4(),
        }
    )
    evaluation = await ComplianceService(
        session, rulesets={"approval-test-v1": _passed_ruleset()}
    ).evaluate_candidate(
        trusted_context=evaluation_context,
        proposal=ComplianceAgentProposal(
            draft_version_id=draft_version_id,
            semantic_finding_proposals=(),
            repairable=False,
            requires_human_review=False,
        ),
        deterministic_result=DeterministicComplianceResult(
            draft_version_id=draft_version_id,
            ruleset_version="approval-test-v1",
            result_hash="b" * 64,
            finding_refs=(),
            findings=(),
            hard_blocked=False,
        ),
        operation_id=evaluation_context.operation_id,
    )
    async with session.begin():
        run = await session.get(AgentRun, context.run_id)
        conversation = await session.get(Conversation, context.conversation_id)
        evaluation_record = await session.get(ComplianceEvaluation, evaluation.evaluation_id)
        assert run is not None and conversation is not None and evaluation_record is not None
        run.started_at = datetime.now(UTC)
        run.checkpoint_thread_id = str(run.run_id)
        run.lease_owner = "approval-test-worker"
        run.lease_expires_at = datetime.now(UTC) + timedelta(minutes=1)
        conversation.active_turn_id = context.turn_id
        return ApprovalReadyDraft(
            tenant_id=tenant_id,
            case_id=context.case_id,
            conversation_id=context.conversation_id,
            turn_id=context.turn_id,
            run_id=context.run_id,
            draft_version_id=draft_version_id,
            content_hash=evaluation_record.draft_content_hash,
            compliance_evaluation_id=evaluation.evaluation_id,
            basis_snapshot_hash=evaluation_record.basis_snapshot_hash,
        )


@pytest.fixture
def actor_factory(session: AsyncSession):
    """Create an active human actor with exact Case-scoped permissions."""

    async def create(
        *,
        tenant_id: UUID,
        case_id: UUID,
        role: HumanRole,
        permissions: tuple[Permission, ...],
        available_for_assignment: bool = True,
    ) -> AuthorizedActor:
        user = User()
        session.add(user)
        await session.flush()
        membership = TenantMembership(tenant_id=tenant_id, user_id=user.user_id)
        session.add(membership)
        await session.flush()
        session.add(MembershipRoleAssignment(membership_id=membership.membership_id, role=role.value))
        session.add_all(
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case_id,
                permission=permission.value,
            )
            for permission in permissions
        )
        if role is HumanRole.COMPLIANCE_REVIEWER:
            session.add(
                ReviewerAvailabilityState(
                    membership_id=membership.membership_id,
                    tenant_id=tenant_id,
                    available_for_assignment=available_for_assignment,
                )
            )
        await session.commit()
        actor = await AuthorizationService(SecurityRepository(session)).resolve_human_actor(
            user_id=user.user_id,
            tenant_id=tenant_id,
            correlation_id="draft-approval-test",
        )
        await session.commit()
        return actor

    return create


async def create_handler(
    actor_factory, *, tenant_id: UUID, case_id: UUID
) -> AuthorizedActor:
    return await actor_factory(
        tenant_id=tenant_id,
        case_id=case_id,
        role=HumanRole.CASE_HANDLER,
        permissions=(Permission.DRAFT_SUBMIT,),
    )


async def create_reviewer(
    actor_factory, *, tenant_id: UUID, case_id: UUID, available: bool = True
) -> AuthorizedActor:
    return await actor_factory(
        tenant_id=tenant_id,
        case_id=case_id,
        role=HumanRole.COMPLIANCE_REVIEWER,
        permissions=(Permission.DRAFT_APPROVE,),
        available_for_assignment=available,
    )
