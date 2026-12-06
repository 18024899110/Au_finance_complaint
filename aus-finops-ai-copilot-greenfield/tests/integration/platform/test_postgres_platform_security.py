import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.models.security import MembershipRoleAssignment, Tenant, TenantMembership, User
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.types import HumanRole
from apps.api.app.services.audit_service import AuditEvent, AuditService


@pytest.mark.asyncio
async def test_postgres_migration_enforces_append_only_audit_log() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            tenant = Tenant()
            user = User()
            session.add_all([tenant, user])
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
            await session.flush()

            actor = await AuthorizationService(SecurityRepository(session)).resolve_human_actor(
                user_id=user.user_id, tenant_id=tenant.tenant_id, correlation_id=str(uuid4())
            )
            audit = await AuditService(session).record(
                AuditEvent(
                    tenant_id=tenant.tenant_id,
                    actor=actor,
                    action="integration.audit_created",
                    object_type="integration_test",
                    object_id=str(uuid4()),
                    data_classification="operational",
                    before_summary=None,
                    after_summary={"state": "created"},
                    metadata={},
                )
            )

            with pytest.raises(DBAPIError):
                await session.execute(
                    text("UPDATE audit_logs SET action = 'mutated' WHERE audit_id = :audit_id"),
                    {"audit_id": audit.audit_id},
                )
            await session.rollback()
    finally:
        await engine.dispose()
