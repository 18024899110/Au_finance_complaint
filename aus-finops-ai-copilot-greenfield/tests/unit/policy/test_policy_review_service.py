from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.policy import (
    PolicyVersionLifecycleEvent,
    PolicyVersionLifecycleState,
    TenantPolicy,
    TenantPolicyVersion,
)
from apps.api.app.models.security import Tenant
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.policy_review_service import PolicyReviewConflict, PolicyReviewService


def _actor(*, tenant_id, user_id, role: HumanRole) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(), actor_type=ActorType.HUMAN, user_id=user_id, tenant_id=tenant_id,
        membership_id=uuid4(), roles=frozenset({role}), direct_permissions=frozenset(),
        correlation_id="policy-review-test",
    )


async def _pending_review(session: AsyncSession) -> tuple[TenantPolicy, TenantPolicyVersion, object]:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    uploader = uuid4()
    source = EvidenceSource(tenant_id=tenant.tenant_id, case_id=None, source_kind="tenant_policy", source_role="policy", created_by_type="human", created_by_id=uploader)
    session.add(source)
    await session.flush()
    source_version = EvidenceSourceVersion(tenant_id=tenant.tenant_id, source_id=source.source_id, version_number=1, sanitized_checksum="a" * 64, processing_status="ready")
    policy = TenantPolicy(tenant_id=tenant.tenant_id, title="Cards", product_area="cards", jurisdiction="AU", lifecycle_status="active", created_by=uploader, version=1)
    session.add_all((source_version, policy))
    await session.flush()
    version = TenantPolicyVersion(tenant_id=tenant.tenant_id, policy_id=policy.policy_id, source_id=source.source_id, source_version_id=source_version.source_version_id, version_number=1, effective_from=date(2026, 1, 1), approval_status="not_submitted", activation_status="processing", content_hash="a" * 64)
    session.add(version)
    await session.flush()
    session.add_all((
        PolicyVersionLifecycleState(policy_version_id=version.policy_version_id, tenant_id=tenant.tenant_id, policy_id=policy.policy_id, source_version_id=source_version.source_version_id, approval_status="not_submitted", activation_status="pending_review"),
        PolicyVersionLifecycleEvent(policy_version_id=version.policy_version_id, event_number=1, event_type="safe_processing_completed", approval_status="not_submitted", activation_status="pending_review", actor_id=None, reason_code="safe_processing_completed"),
    ))
    await session.commit()
    return policy, version, tenant


@pytest.mark.asyncio
async def test_independent_reviewer_approves_once_and_preserves_immutable_version(session: AsyncSession) -> None:
    policy, version, tenant = await _pending_review(session)
    tenant_id, policy_id, source_version_id, policy_version_id = (
        tenant.tenant_id,
        policy.policy_id,
        version.source_version_id,
        version.policy_version_id,
    )
    reviewer = _actor(tenant_id=tenant_id, user_id=uuid4(), role=HumanRole.COMPLIANCE_REVIEWER)

    approved = await PolicyReviewService(session).decide(actor=reviewer, tenant_id=tenant_id, policy_id=policy_id, source_version_id=source_version_id, decision="approve", reason="Reviewed", expected_version=1)

    assert approved.approval_status.value == "approved"
    assert approved.activation_status.value == "pending_index"
    with pytest.raises(PolicyReviewConflict, match="not_ready"):
        await PolicyReviewService(session).decide(actor=reviewer, tenant_id=tenant_id, policy_id=policy_id, source_version_id=source_version_id, decision="approve", reason="Again", expected_version=2)
    state = await session.get(PolicyVersionLifecycleState, policy_version_id)
    assert state is not None and state.version == 2
    assert len((await session.scalars(select(PolicyVersionLifecycleEvent))).all()) == 2


@pytest.mark.asyncio
async def test_uploader_cannot_review_own_policy(session: AsyncSession) -> None:
    policy, version, tenant = await _pending_review(session)
    uploader = _actor(tenant_id=tenant.tenant_id, user_id=policy.created_by, role=HumanRole.COMPLIANCE_REVIEWER)

    with pytest.raises(AuthorizationDenied, match="uploader"):
        await PolicyReviewService(session).decide(actor=uploader, tenant_id=tenant.tenant_id, policy_id=policy.policy_id, source_version_id=version.source_version_id, decision="approve", reason="No", expected_version=1)
