from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from apps.api.app.models.experience_operations import (
    ExperienceRescanJob,
    TenantExperienceFeatureConfig,
)
from apps.api.app.models.security import ApprovalRequest, ApprovalRequestStatus, Decision, Tenant
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.four_eyes_approval_service import FourEyesApprovalService
from apps.api.app.services.tenant_experience_configuration_service import (
    TenantExperienceConfigurationConflict,
    TenantExperienceConfigurationService,
)
from packages.schemas.experience import TenantExperienceFeatureConfigRef


def _administrator(tenant_id: UUID, user_id: UUID | None = None) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=user_id or uuid4(),
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({HumanRole.SYSTEM_ADMINISTRATOR}),
        direct_permissions=frozenset(),
        correlation_id="experience-feature-config-test",
    )


def _candidate(tenant_id: UUID) -> TenantExperienceFeatureConfigRef:
    values = {field: uuid4() for field in (
        "privacy_detector_policy_id",
        "generalization_policy_id",
        "reidentification_policy_id",
        "generation_config_id",
        "cooling_off_policy_id",
        "rescan_policy_id",
        "retention_policy_id",
        "retrieval_policy_id",
        "quota_policy_id",
    )}
    return TenantExperienceFeatureConfigRef(
        tenant_id=tenant_id,
        config_version_id=uuid4(),
        enabled=True,
        kill_switch_active=False,
        **values,
    )


@pytest.mark.asyncio
async def test_proposal_is_default_off_until_a_distinct_administrator_approves(session) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    proposer = _administrator(tenant.tenant_id)
    approver = _administrator(tenant.tenant_id)
    candidate = _candidate(tenant.tenant_id)
    service = TenantExperienceConfigurationService(session)

    proposal_id = await service.propose(
        actor=proposer,
        tenant_id=tenant.tenant_id,
        candidate_config=candidate,
        evaluation_report_id=uuid4(),
        evaluation_report_hash="a" * 64,
        operation_id=uuid4(),
    )
    proposed = await session.get(TenantExperienceFeatureConfig, proposal_id)
    assert proposed is not None
    assert proposed.enabled is False
    assert proposed.kill_switch_active is True
    assert proposed.status == "proposed"

    with pytest.raises(PermissionError, match="proposer"):
        await service.approve_and_activate(
            actor=proposer,
            proposal_id=proposal_id,
            expected_proposal_version=1,
            operation_id=uuid4(),
            evaluation_report_hash="a" * 64,
        )

    activated = await service.approve_and_activate(
        actor=approver,
        proposal_id=proposal_id,
        expected_proposal_version=1,
        operation_id=uuid4(),
        evaluation_report_hash="a" * 64,
    )
    assert activated.enabled is True
    assert activated.kill_switch_active is False
    assert activated.four_eyes_approval_id is not None


@pytest.mark.asyncio
async def test_activation_requires_the_exact_evaluation_report_hash(session) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    service = TenantExperienceConfigurationService(session)
    proposal_id = await service.propose(
        actor=_administrator(tenant.tenant_id),
        tenant_id=tenant.tenant_id,
        candidate_config=_candidate(tenant.tenant_id),
        evaluation_report_id=uuid4(),
        evaluation_report_hash="a" * 64,
        operation_id=uuid4(),
    )

    with pytest.raises(TenantExperienceConfigurationConflict, match="hash_mismatch"):
        await service.approve_and_activate(
            actor=_administrator(tenant.tenant_id),
            proposal_id=proposal_id,
            expected_proposal_version=1,
            operation_id=uuid4(),
            evaluation_report_hash="b" * 64,
        )

    request = await session.scalar(select(ApprovalRequest))
    assert request is not None
    assert request.status == ApprovalRequestStatus.PENDING


@pytest.mark.asyncio
async def test_restore_is_blocked_until_overdue_rescans_are_processed(session) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    service = TenantExperienceConfigurationService(session)
    proposer = _administrator(tenant.tenant_id)
    config_id = await service.propose(
        actor=proposer,
        tenant_id=tenant.tenant_id,
        candidate_config=_candidate(tenant.tenant_id),
        evaluation_report_id=uuid4(),
        evaluation_report_hash="a" * 64,
        operation_id=uuid4(),
    )
    await service.approve_and_activate(
        actor=_administrator(tenant.tenant_id),
        proposal_id=config_id,
        expected_proposal_version=1,
        operation_id=uuid4(),
        evaluation_report_hash="a" * 64,
    )
    await service.activate_kill_switch(
        actor=_administrator(tenant.tenant_id),
        tenant_id=tenant.tenant_id,
        reason_code="privacy_incident",
        operation_id=uuid4(),
    )
    await service.request_kill_switch_restore(
        actor=_administrator(tenant.tenant_id), tenant_id=tenant.tenant_id, reason_code="remediated"
    )
    restore_request = await session.scalar(
        select(ApprovalRequest).where(ApprovalRequest.purpose == "kill_switch_restore")
    )
    assert restore_request is not None
    await FourEyesApprovalService(session, SecurityRepository(session)).decide(
        actor=_administrator(tenant.tenant_id),
        request_id=restore_request.request_id,
        decision=Decision.APPROVE,
        reason="independent restore approval",
    )
    session.add(
        ExperienceRescanJob(
            tenant_id=tenant.tenant_id,
            version_id=uuid4(),
            trigger_type="scheduled",
            policy_version_id=uuid4(),
            available_at=datetime.now(UTC),
            status="pending",
        )
    )
    await session.flush()

    with pytest.raises(TenantExperienceConfigurationConflict, match="overdue"):
        await service.restore_kill_switch(
            actor=_administrator(tenant.tenant_id),
            tenant_id=tenant.tenant_id,
            reason_code="attempted_restore",
            operation_id=uuid4(),
            evaluation_report_hash="a" * 64,
        )
