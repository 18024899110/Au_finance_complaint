from uuid import uuid4

import pytest

from apps.api.app.models.experience_operations import TenantExperienceFeatureConfig
from apps.api.app.models.security import KillSwitchScope, Tenant
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.experience_feature_gate import (
    EXPERIENCE_FEATURE_KEY,
    ExperienceFeatureGate,
    ExperienceFeatureUnavailable,
)
from apps.api.app.services.kill_switch_service import KillSwitchService


def _administrator(tenant_id):
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({HumanRole.SYSTEM_ADMINISTRATOR}),
        direct_permissions=frozenset(),
        correlation_id="experience-feature-gate-test",
    )


async def _approved_configuration(session, tenant_id):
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
        "four_eyes_approval_id",
    )}
    config = TenantExperienceFeatureConfig(
        tenant_id=tenant_id,
        config_version_id=uuid4(),
        enabled=True,
        kill_switch_active=False,
        status="approved",
        **values,
    )
    session.add(config)
    await session.flush()
    return config


@pytest.mark.asyncio
async def test_gate_is_default_off_without_an_approved_complete_configuration(session) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()

    with pytest.raises(ExperienceFeatureUnavailable, match="not_approved"):
        await ExperienceFeatureGate(session).require_retrieval_enabled(
            tenant_id=tenant.tenant_id, retrieval_config_version="retrieval-v1"
        )


@pytest.mark.asyncio
async def test_platform_kill_switch_overrides_an_approved_experience_configuration(session) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    await _approved_configuration(session, tenant.tenant_id)
    actor = _administrator(tenant.tenant_id)
    await KillSwitchService(session, SecurityRepository(session)).engage(
        actor=actor,
        scope=KillSwitchScope.FEATURE,
        feature_key=EXPERIENCE_FEATURE_KEY,
        reason="test emergency stop",
    )

    with pytest.raises(ExperienceFeatureUnavailable, match="kill_switch_active"):
        await ExperienceFeatureGate(session).require_retrieval_enabled(
            tenant_id=tenant.tenant_id, retrieval_config_version="retrieval-v1"
        )
