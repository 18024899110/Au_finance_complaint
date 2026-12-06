from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.dependencies import get_current_actor
from apps.api.app.main import app
from apps.api.app.models.policy import TenantPolicy
from apps.api.app.models.security import Tenant
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole


def _actor(tenant_id):
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({HumanRole.KNOWLEDGE_MANAGER}),
        direct_permissions=frozenset(),
        correlation_id="policy-metadata-test",
    )


@pytest.mark.asyncio
async def test_policy_metadata_projection_excludes_body_and_storage_details(client, session: AsyncSession) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    session.add(
        TenantPolicy(
            tenant_id=tenant.tenant_id,
            title="Deposit policy",
            product_area="deposits",
            jurisdiction="AU",
            lifecycle_status="pending_review",
            version=1,
            created_by=uuid4(),
        )
    )
    await session.commit()
    app.dependency_overrides[get_current_actor] = lambda: _actor(tenant.tenant_id)

    response = await client.get("/api/v1/policies")

    assert response.status_code == 200
    body = response.json()["policies"][0]
    assert body["title"] == "Deposit policy"
    assert "content" not in body
    assert "storage_key" not in body
    app.dependency_overrides.pop(get_current_actor, None)
