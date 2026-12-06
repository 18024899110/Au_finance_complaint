from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.config import Settings
from apps.api.app.db.base import Base
from apps.api.app.models.security import AuditLog, MembershipRoleAssignment, Tenant, UserCredential
from scripts.bootstrap_alias_knowledge_managers import _ACCOUNTS, create_alias_knowledge_managers


@pytest.mark.asyncio
async def test_creates_two_distinct_audited_knowledge_managers_for_an_existing_tenant(tmp_path) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'knowledge-managers.db'}"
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
        async with factory() as session, session.begin():
            tenant = Tenant()
            session.add(tenant)
            await session.flush()
            tenant_id = tenant.tenant_id

        accounts = await create_alias_knowledge_managers(
            settings=settings,
            tenant_id=tenant_id,
            passwords={email: f"test-password-{index}-long" for index, (email, _) in enumerate(_ACCOUNTS)},
        )

        assert len(accounts) == 2
        assert accounts[0].user_id != accounts[1].user_id
        async with factory() as session:
            assert await session.scalar(select(func.count()).select_from(UserCredential)) == 2
            assert await session.scalar(
                select(func.count())
                .select_from(MembershipRoleAssignment)
                .where(MembershipRoleAssignment.role == "knowledge_manager")
            ) == 2
            assert await session.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "bootstrap.alias_knowledge_manager_created")
            ) == 2
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_rejects_alias_knowledge_manager_bootstrap_outside_development(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'blocked.db'}",
        environment="production",
        local_token_issuer_enabled=False,
        development_account_auth_enabled=False,
    )
    with pytest.raises(RuntimeError, match="development"):
        await create_alias_knowledge_managers(
            settings=settings,
            tenant_id=uuid4(),
            passwords={email: "test-password-very-long" for email, _ in _ACCOUNTS},
        )
