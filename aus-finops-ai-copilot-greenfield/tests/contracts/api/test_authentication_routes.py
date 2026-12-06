from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.config import Settings, get_settings
from apps.api.app.main import app
from apps.api.app.models.security import Tenant
from apps.api.app.services.account_authentication_service import AccountAuthenticationService


@pytest.mark.asyncio
async def test_login_and_session_projection_use_opaque_development_session(client, session: AsyncSession) -> None:
    settings = Settings(
        jwt_secret="s" * 32,
        environment="development",
        development_account_auth_enabled=True,
        development_auth_pepper="p" * 32,
    )
    app.dependency_overrides[get_settings] = lambda: settings
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    service = AccountAuthenticationService(session, settings)
    code = await service.create_invitation(tenant_id=tenant.tenant_id, created_by=tenant.tenant_id)
    await service.register(
        email="handler@example.test",
        password="correct horse battery staple",
        display_name="Case Handler",
        invitation_code=code,
    )
    await session.commit()

    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "handler@example.test", "password": "correct horse battery staple"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["session_token"]
    assert "jwt" not in body["session_token"].lower()

    projection = await client.get(
        "/api/v1/session",
        headers={
            "X-Development-Session": body["session_token"],
            "Authorization": f"Bearer {body['session_token']}",
        },
    )
    assert projection.status_code == 200
    assert projection.json()["roles"] == ["case_handler"]
    app.dependency_overrides.pop(get_settings, None)


@pytest.mark.asyncio
async def test_authentication_is_hard_disabled_by_default(client) -> None:
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "handler@example.test", "password": "correct horse battery staple"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "invalid_credentials"}
