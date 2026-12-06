from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.config import Settings
from apps.api.app.db.base import Base
from apps.api.app.models.security import Tenant
from apps.api.app.security.authentication import decode_access_token_claims
from apps.api.app.security.types import HumanRole
from scripts.bootstrap_local_operator import create_operator


@pytest.mark.asyncio
async def test_creates_development_operator_and_legacy_bridge_token(tmp_path) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'operator.db'}"
    settings = Settings(
        database_url=database_url,
        jwt_secret="s" * 32,
        environment="development",
        local_token_issuer_enabled=True,
    )
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        result = await create_operator(
            settings=settings,
            display_name="Local Reviewer",
            role=HumanRole.COMPLIANCE_REVIEWER,
            tenant_id=None,
            issue_token=True,
        )

        assert result.role == HumanRole.COMPLIANCE_REVIEWER.value
        assert result.access_token is not None
        claims = decode_access_token_claims(result.access_token, settings)
        assert claims.user_id == result.user_id
        assert claims.tenant_id == result.tenant_id
        remaining = (claims.expires_at - datetime.now(UTC)).total_seconds()
        assert remaining > settings.development_session_absolute_seconds - 10
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_reuses_existing_tenant_without_creating_another(tmp_path) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'operator.db'}"
    settings = Settings(database_url=database_url, jwt_secret="s" * 32)
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session, session.begin():
            tenant = Tenant()
            session.add(tenant)
            await session.flush()
            tenant_id = tenant.tenant_id

        result = await create_operator(
            settings=settings,
            display_name="Local Knowledge Manager",
            role=HumanRole.KNOWLEDGE_MANAGER,
            tenant_id=tenant_id,
            issue_token=False,
        )

        async with factory() as session:
            tenant_count = await session.scalar(select(func.count()).select_from(Tenant))
        assert result.tenant_id == tenant_id
        assert result.access_token is None
        assert tenant_count == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_rejects_operator_bootstrap_outside_development() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///blocked-operator.db",
        jwt_secret="s" * 32,
        environment="production",
        local_token_issuer_enabled=False,
        development_account_auth_enabled=False,
    )

    with pytest.raises(RuntimeError, match="development"):
        await create_operator(
            settings=settings,
            display_name="Blocked Operator",
            role=HumanRole.CASE_HANDLER,
            tenant_id=None,
            issue_token=False,
        )
