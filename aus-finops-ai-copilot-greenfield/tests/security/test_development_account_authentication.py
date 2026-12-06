from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.config import Settings
from apps.api.app.db.base import Base
from apps.api.app.models.security import MembershipRoleAssignment, Tenant
from apps.api.app.services.account_authentication_service import (
    AccountAuthenticationError,
    AccountAuthenticationService,
    InvitationError,
)


def _settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url,
        environment="development",
        development_account_auth_enabled=True,
        development_auth_pepper="p" * 32,
    )


@pytest.mark.asyncio
async def test_invitation_registration_creates_case_handler_and_consumes_code(tmp_path) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'auth.db'}"
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session, session.begin():
            tenant = Tenant()
            session.add(tenant)
            await session.flush()
            service = AccountAuthenticationService(session, _settings(database_url))
            code = await service.create_invitation(tenant_id=tenant.tenant_id, created_by=tenant.tenant_id)
            user = await service.register(
                email="handler@example.test",
                password="correct horse battery staple",
                display_name="Case Handler",
                invitation_code=code,
            )
            assert user.normalized_email == "handler@example.test"
            roles = await session.scalars(
                select(MembershipRoleAssignment.role).where(MembershipRoleAssignment.role == "case_handler")
            )
            assert "case_handler" in roles.all()
            with pytest.raises(InvitationError):
                await service.register(
                    email="second@example.test",
                    password="correct horse battery staple",
                    display_name="Second",
                    invitation_code=code,
                )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_login_session_is_opaque_and_revocable(tmp_path) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'auth-session.db'}"
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session, session.begin():
            tenant = Tenant()
            session.add(tenant)
            await session.flush()
            service = AccountAuthenticationService(session, _settings(database_url))
            code = await service.create_invitation(tenant_id=tenant.tenant_id, created_by=tenant.tenant_id)
            await service.register(
                email="handler@example.test",
                password="correct horse battery staple",
                display_name="Case Handler",
                invitation_code=code,
            )
            secret = await service.login(email="HANDLER@example.test", password="correct horse battery staple")
            assert len(secret.value) >= 32
            authenticated = await service.authenticate_session(secret.value)
            assert authenticated.expires_at == secret.expires_at
            await service.revoke(secret.value)
            with pytest.raises(AccountAuthenticationError):
                await service.authenticate_session(secret.value)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_expired_invitation_is_non_enumerating(tmp_path) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'auth-expired.db'}"
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session, session.begin():
            tenant = Tenant()
            session.add(tenant)
            await session.flush()
            service = AccountAuthenticationService(session, _settings(database_url))
            code = await service.create_invitation(
                tenant_id=tenant.tenant_id,
                created_by=tenant.tenant_id,
                expires_at=datetime.now(UTC) - timedelta(seconds=1),
            )
            with pytest.raises(InvitationError, match="invitation_unavailable"):
                await service.register(
                    email="handler@example.test",
                    password="correct horse battery staple",
                    display_name="Case Handler",
                    invitation_code=code,
                )
    finally:
        await engine.dispose()
