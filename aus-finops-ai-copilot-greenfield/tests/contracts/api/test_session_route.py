"""Session projection is database-backed and contains no content scope or token."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.config import Settings, get_settings
from apps.api.app.main import app
from apps.api.app.models.security import MembershipRoleAssignment, Tenant, TenantMembership, User
from apps.api.app.security.types import HumanRole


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
async def test_session_projection_uses_display_name_and_role_capabilities(client, session: AsyncSession) -> None:
    settings = Settings(jwt_secret="s" * 32, environment="development")
    app.dependency_overrides[get_settings] = lambda: settings
    tenant = Tenant()
    user = User(display_name="Lin Wei")
    session.add_all((tenant, user))
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add(
        MembershipRoleAssignment(
            membership_id=membership.membership_id,
            role=HumanRole.CASE_HANDLER.value,
        )
    )
    await session.commit()

    response = await client.get(
        "/api/v1/session",
        headers={"Authorization": f"Bearer {_token(user_id=user.user_id, tenant_id=tenant.tenant_id, settings=settings)}"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["display_name"] == "Lin Wei"
    assert body["roles"] == [HumanRole.CASE_HANDLER.value]
    assert "case.read" in body["capabilities"]
    assert "attachment.upload" in body["capabilities"]
    assert "attachment.reprocess" in body["capabilities"]
    assert "tenant_id" in body and "access_token" not in body
    assert "case_ids" not in body and "permissions" not in body
    app.dependency_overrides.pop(get_settings, None)


@pytest.mark.asyncio
async def test_session_projection_rejects_inactive_membership(client, session: AsyncSession) -> None:
    settings = Settings(jwt_secret="s" * 32, environment="development")
    app.dependency_overrides[get_settings] = lambda: settings
    tenant = Tenant()
    user = User()
    session.add_all((tenant, user))
    await session.flush()
    session.add(TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id, status="revoked"))
    await session.commit()

    response = await client.get(
        "/api/v1/session",
        headers={"Authorization": f"Bearer {_token(user_id=user.user_id, tenant_id=tenant.tenant_id, settings=settings)}"},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "access_denied"}
    app.dependency_overrides.pop(get_settings, None)
