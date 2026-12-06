from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.policy import (
    PolicyVersionLifecycleState,
    TenantPolicy,
    TenantPolicyVersion,
)
from apps.api.app.models.security import Tenant
from apps.api.app.repositories.policy_repository import PolicyRepository


@pytest.mark.asyncio
async def test_applicable_policy_versions_are_tenant_scoped_and_current(session: AsyncSession) -> None:
    tenant, other_tenant = Tenant(), Tenant()
    session.add_all((tenant, other_tenant))
    await session.flush()
    policy = TenantPolicy(
        tenant_id=tenant.tenant_id,
        title="Card disputes",
        product_area="cards",
        jurisdiction="AU",
        lifecycle_status="active",
        created_by=uuid4(),
        version=1,
    )
    session.add(policy)
    await session.flush()
    current = TenantPolicyVersion(
        tenant_id=tenant.tenant_id,
        policy_id=policy.policy_id,
        source_id=uuid4(),
        source_version_id=uuid4(),
        version_number=1,
        effective_from=date(2026, 1, 1),
        approval_status="approved",
        activation_status="active",
        content_hash="a" * 64,
    )
    session.add(current)
    await session.flush()
    session.add(
        PolicyVersionLifecycleState(
            policy_version_id=current.policy_version_id,
            tenant_id=tenant.tenant_id,
            policy_id=policy.policy_id,
            source_version_id=current.source_version_id,
            approval_status="approved",
            activation_status="active",
        )
    )
    policy.current_policy_version_id = current.policy_version_id
    await session.flush()

    results = await PolicyRepository(session).list_applicable_current_versions(
        tenant_id=tenant.tenant_id,
        product_area="cards",
        jurisdiction="AU",
        applicability_date=date(2026, 8, 17),
    )

    assert [item.policy_version_id for item in results] == [current.policy_version_id]
    assert (
        await PolicyRepository(session).list_applicable_current_versions(
            tenant_id=other_tenant.tenant_id,
            product_area="cards",
            jurisdiction="AU",
            applicability_date=date(2026, 8, 17),
        )
        == ()
    )


@pytest.mark.asyncio
async def test_policy_activation_requires_pending_version_and_cas(session: AsyncSession) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    policy = TenantPolicy(
        tenant_id=tenant.tenant_id,
        title="Card disputes",
        product_area="cards",
        jurisdiction="AU",
        lifecycle_status="active",
        pending_policy_version_id=uuid4(),
        created_by=uuid4(),
        version=3,
    )
    session.add(policy)
    await session.flush()

    repository = PolicyRepository(session)
    assert await repository.activate_version(
        tenant_id=tenant.tenant_id,
        policy_id=policy.policy_id,
        policy_version_id=policy.pending_policy_version_id,
        expected_policy_version=2,
    ) is None
    activated = await repository.activate_version(
        tenant_id=tenant.tenant_id,
        policy_id=policy.policy_id,
        policy_version_id=policy.pending_policy_version_id,
        expected_policy_version=3,
    )
    assert activated is not None
    assert activated.current_policy_version_id is not None
    assert activated.pending_policy_version_id is None
