from uuid import uuid4

import pytest

from apps.api.app.models.experience_privacy import ExperiencePrivacyAssessment
from apps.api.app.models.historical_experience import (
    ExperienceVersion,
    ExperienceVersionLifecycleState,
)
from apps.api.app.models.security import Tenant
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.experience_review_service import (
    ExperienceReviewConflict,
    ExperienceReviewService,
)
from packages.schemas.experience import ExperienceApprovalStage, ExperienceLifecycleStatus


def _actor(tenant_id, role, user_id=None):
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=user_id or uuid4(),
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({role}),
        direct_permissions=frozenset(),
        correlation_id="test",
    )


def _privacy_assessment(*, tenant_id, version_id) -> ExperiencePrivacyAssessment:
    return ExperiencePrivacyAssessment(
        tenant_id=tenant_id,
        version_id=version_id,
        detector_bundle_hash="c" * 64,
        generalization_policy_hash="d" * 64,
        residual_scan_hash="e" * 64,
        fidelity_result_hash="f" * 64,
        reidentification_policy_hash="1" * 64,
        risk_level="low",
        publishable=True,
    )


@pytest.mark.asyncio
async def test_knowledge_approval_must_use_atomic_publication_command(session) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    experience_id, version_id = uuid4(), uuid4()
    version = ExperienceVersion(
        version_id=version_id,
        experience_id=experience_id,
        tenant_id=tenant.tenant_id,
        version_no=1,
        lifecycle_status=ExperienceLifecycleStatus.PRIVACY_REVIEW_PENDING.value,
        structured_content={"issue": "fee"},
        canonical_search_text="fee",
        content_hash="a" * 64,
        source_snapshot_hash="b" * 64,
    )
    assessment = _privacy_assessment(tenant_id=tenant.tenant_id, version_id=version_id)
    state = ExperienceVersionLifecycleState(
        version_id=version_id,
        experience_id=experience_id,
        tenant_id=tenant.tenant_id,
        lifecycle_status=ExperienceLifecycleStatus.PRIVACY_REVIEW_PENDING.value,
    )
    session.add_all((version, assessment))
    await session.flush()
    state.privacy_assessment_id = assessment.assessment_id
    session.add(state)
    await session.flush()
    privacy_user = uuid4()
    privacy = _actor(tenant.tenant_id, HumanRole.COMPLIANCE_REVIEWER, privacy_user)
    knowledge = _actor(tenant.tenant_id, HumanRole.KNOWLEDGE_MANAGER)
    service = ExperienceReviewService(session)
    await service.decide(
        actor=privacy,
        version_id=version_id,
        content_hash="a" * 64,
        stage=ExperienceApprovalStage.PRIVACY,
        decision="approve",
        reason="privacy passed",
    )
    with pytest.raises(ExperienceReviewConflict, match="publication_command"):
        await service.decide(
            actor=knowledge,
            version_id=version_id,
            content_hash="a" * 64,
            stage=ExperienceApprovalStage.KNOWLEDGE,
            decision="approve",
            reason="quality passed",
        )
    assert state.lifecycle_status == ExperienceLifecycleStatus.KNOWLEDGE_REVIEW_PENDING.value


@pytest.mark.asyncio
async def test_same_person_cannot_complete_both_stages(session) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    experience_id, version_id = uuid4(), uuid4()
    session.add_all(
        (
            ExperienceVersion(
                version_id=version_id,
                experience_id=experience_id,
                tenant_id=tenant.tenant_id,
                version_no=1,
                lifecycle_status=ExperienceLifecycleStatus.PRIVACY_REVIEW_PENDING.value,
                structured_content={"issue": "fee"},
                canonical_search_text="fee",
                content_hash="a" * 64,
                source_snapshot_hash="b" * 64,
            ),
            ExperienceVersionLifecycleState(
                version_id=version_id,
                experience_id=experience_id,
                tenant_id=tenant.tenant_id,
                lifecycle_status=ExperienceLifecycleStatus.PRIVACY_REVIEW_PENDING.value,
            ),
        )
    )
    await session.flush()
    assessment = _privacy_assessment(tenant_id=tenant.tenant_id, version_id=version_id)
    session.add(assessment)
    await session.flush()
    state = await session.get(ExperienceVersionLifecycleState, version_id)
    assert state is not None
    state.privacy_assessment_id = assessment.assessment_id
    await session.flush()
    actor = _actor(tenant.tenant_id, HumanRole.COMPLIANCE_REVIEWER)
    service = ExperienceReviewService(session)
    await service.decide(
        actor=actor,
        version_id=version_id,
        content_hash="a" * 64,
        stage=ExperienceApprovalStage.PRIVACY,
        decision="approve",
        reason="privacy passed",
    )
    knowledge_actor = _actor(tenant.tenant_id, HumanRole.KNOWLEDGE_MANAGER, actor.user_id)
    with pytest.raises(ExperienceReviewConflict, match="publication_command"):
        await service.decide(
            actor=knowledge_actor,
            version_id=version_id,
            content_hash="a" * 64,
            stage=ExperienceApprovalStage.KNOWLEDGE,
            decision="approve",
            reason="quality passed",
        )
