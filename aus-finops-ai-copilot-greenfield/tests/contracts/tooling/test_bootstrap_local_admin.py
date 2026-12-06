from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.config import Settings
from apps.api.app.db.base import Base
from apps.api.app.models.security import MembershipRoleAssignment, UserCredential
from scripts.bootstrap_local_admin import create_admin


@pytest.mark.asyncio
async def test_bootstrap_local_admin_creates_human_admin_without_token(tmp_path) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'admin.db'}"
    settings = Settings(
        database_url=database_url,
        environment="development",
        development_account_auth_enabled=True,
        development_auth_pepper="p" * 32,
    )
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        result = await create_admin(
            settings=settings,
            email="admin@example.test",
            display_name="Local Admin",
            password="correct horse battery staple",
            tenant_id=None,
        )
        assert result["role"] == "system_administrator"
        async with factory() as session:
            assert await session.scalar(select(UserCredential)) is not None
            assert await session.scalar(
                select(MembershipRoleAssignment).where(
                    MembershipRoleAssignment.role == "system_administrator"
                )
            ) is not None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_bootstrap_admin_rejects_production(tmp_path) -> None:
    with pytest.raises(ValueError, match="outside development"):
        Settings(
            database_url=f"sqlite+aiosqlite:///{tmp_path / 'admin.db'}",
            environment="production",
            development_account_auth_enabled=True,
        )
