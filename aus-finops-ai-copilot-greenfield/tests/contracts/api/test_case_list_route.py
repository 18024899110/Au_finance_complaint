"""Case list returns only resource grants in the authenticated tenant."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.config import Settings, get_settings
from apps.api.app.main import app
from apps.api.app.models.conversation import Case
from apps.api.app.models.security import (
    AuditLog,
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import HumanRole, ResourceType


def _token(*, user_id, tenant_id, settings: Settings) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": str(user_id),
            "tenant_id": str(tenant_id),
            "iat": now,
            "exp": now + timedelta(minutes=10),
            "jti": str(uuid4()),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


@pytest.mark.asyncio
async def test_case_list_is_limited_to_active_case_grants(client, session: AsyncSession) -> None:
    settings = Settings(jwt_secret="s" * 32, environment="development")
    app.dependency_overrides[get_settings] = lambda: settings

    tenant = Tenant()
    other_tenant = Tenant()
    user = User(display_name="Case Handler")
    session.add_all((tenant, other_tenant, user))
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add(MembershipRoleAssignment(membership_id=membership.membership_id, role=HumanRole.CASE_HANDLER.value))
    visible = Case(tenant_id=tenant.tenant_id, updated_at=datetime(2026, 8, 22, tzinfo=UTC))
    hidden = Case(tenant_id=tenant.tenant_id)
    cross_tenant = Case(tenant_id=other_tenant.tenant_id)
    session.add_all((visible, hidden, cross_tenant))
    await session.flush()
    session.add(
        ResourcePermissionGrant(
            membership_id=membership.membership_id,
            resource_type=ResourceType.CASE.value,
            resource_id=visible.case_id,
            permission=Permission.CASE_READ.value,
        )
    )
    await session.commit()

    response = await client.get(
        "/api/v1/cases",
        headers={
            "Authorization": f"Bearer {_token(user_id=user.user_id, tenant_id=tenant.tenant_id, settings=settings)}"
        },
    )

    assert response.status_code == 200
    assert [item["case_id"] for item in response.json()["cases"]] == [str(visible.case_id)]
    assert "tenant_id" not in response.json()["cases"][0]
    app.dependency_overrides.pop(get_settings, None)


@pytest.mark.asyncio
async def test_case_handler_can_create_and_immediately_read_a_new_case(client, session: AsyncSession) -> None:
    settings = Settings(jwt_secret="s" * 32, environment="development")
    app.dependency_overrides[get_settings] = lambda: settings
    tenant = Tenant()
    user = User(display_name="Case Handler")
    session.add_all((tenant, user))
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add(MembershipRoleAssignment(membership_id=membership.membership_id, role=HumanRole.CASE_HANDLER.value))
    await session.commit()

    headers = {
        "Authorization": f"Bearer {_token(user_id=user.user_id, tenant_id=tenant.tenant_id, settings=settings)}"
    }
    created = await client.post("/api/v1/cases", headers=headers)

    assert created.status_code == 201
    case_id = created.json()["case_id"]
    case_uuid = UUID(case_id)
    listed = await client.get("/api/v1/cases", headers=headers)
    assert listed.status_code == 200
    assert [item["case_id"] for item in listed.json()["cases"]] == [case_id]

    grants = list(
        await session.scalars(
            select(ResourcePermissionGrant).where(
                ResourcePermissionGrant.membership_id == membership.membership_id,
                ResourcePermissionGrant.resource_id == case_uuid,
            )
        )
    )
    assert Permission.CASE_READ.value in {grant.permission for grant in grants}
    assert await session.scalar(
        select(AuditLog).where(AuditLog.action == "case.created", AuditLog.object_id == case_id)
    ) is not None
    app.dependency_overrides.pop(get_settings, None)
