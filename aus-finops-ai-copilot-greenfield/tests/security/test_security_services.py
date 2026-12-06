from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.security import (
    ApprovalPurpose,
    ApprovalRequestStatus,
    AuditLog,
    Decision,
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService, ResourceNotFound, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import HumanRole, ResourceType
from apps.api.app.services.configuration_service import ConfigurationService
from apps.api.app.services.four_eyes_approval_service import FourEyesApprovalService


@pytest.fixture
async def session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


async def add_admin(session: AsyncSession, tenant_id: UUID) -> UUID:
    user = User(user_id=uuid4())
    membership = TenantMembership(tenant_id=tenant_id, user_id=user.user_id)
    session.add_all([user, membership])
    await session.flush()
    session.add(
        MembershipRoleAssignment(
            membership_id=membership.membership_id,
            role=HumanRole.SYSTEM_ADMINISTRATOR.value,
        )
    )
    await session.flush()
    return user.user_id


@pytest.mark.asyncio
async def test_actor_resolution_and_resource_scope_are_database_backed(session: AsyncSession) -> None:
    tenant = Tenant()
    user = User()
    session.add_all([tenant, user])
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
    allowed_case_id = uuid4()
    session.add(membership)
    await session.flush()
    session.add_all(
        [
            MembershipRoleAssignment(
                membership_id=membership.membership_id,
                role=HumanRole.CASE_HANDLER.value,
            ),
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=allowed_case_id,
                permission=Permission.CASE_READ.value,
            ),
        ]
    )
    await session.commit()

    service = AuthorizationService(SecurityRepository(session))
    actor = await service.resolve_human_actor(
        user_id=user.user_id, tenant_id=tenant.tenant_id, correlation_id="test"
    )
    await service.require(
        actor,
        Permission.CASE_READ,
        ResourceRef(ResourceType.CASE, allowed_case_id),
    )
    with pytest.raises(ResourceNotFound):
        await service.require(
            actor,
            Permission.CASE_READ,
            ResourceRef(ResourceType.CASE, uuid4()),
        )


@pytest.mark.asyncio
async def test_four_eyes_requires_a_distinct_administrator(session: AsyncSession) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    proposer_id = await add_admin(session, tenant.tenant_id)
    approver_id = await add_admin(session, tenant.tenant_id)
    await session.commit()
    authorization = AuthorizationService(SecurityRepository(session))
    proposer = await authorization.resolve_human_actor(
        user_id=proposer_id, tenant_id=tenant.tenant_id, correlation_id="proposer"
    )
    approver = await authorization.resolve_human_actor(
        user_id=approver_id, tenant_id=tenant.tenant_id, correlation_id="approver"
    )
    approvals = FourEyesApprovalService(session, SecurityRepository(session))
    request = await approvals.propose(
        actor=proposer,
        purpose=ApprovalPurpose.HIGH_RISK_ACCESS_CHANGE,
        target_type="membership",
        target_id=uuid4(),
        target_version=1,
        target_hash="a" * 64,
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    request_id = request.request_id
    await session.commit()

    with pytest.raises(PermissionError):
        await approvals.decide(
            actor=proposer,
            request_id=request_id,
            decision=Decision.APPROVE,
            reason="self approval is forbidden",
        )
    await session.rollback()
    completed = await approvals.decide(
        actor=approver,
        request_id=request_id,
        decision=Decision.APPROVE,
        reason="independent approval",
    )
    assert completed.status == ApprovalRequestStatus.APPROVED
    actions = list((await session.scalars(select(AuditLog.action))).all())
    assert actions == ["approval.proposed", "approval.decided"]


@pytest.mark.asyncio
async def test_configuration_version_is_hashed_and_activation_uses_cas(session: AsyncSession) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    administrator_id = await add_admin(session, tenant.tenant_id)
    await session.commit()
    actor = await AuthorizationService(SecurityRepository(session)).resolve_human_actor(
        user_id=administrator_id, tenant_id=tenant.tenant_id, correlation_id="configuration"
    )
    configurations = ConfigurationService(session)
    version = await configurations.create_version(
        actor=actor,
        tenant_id=tenant.tenant_id,
        key="feature.example",
        payload={"enabled": False},
        schema_version="1",
    )
    projection = await configurations.activate(
        actor=actor,
        configuration_version_id=version.configuration_version_id,
        expected_projection_version=None,
    )
    assert len(version.payload_hash) == 64
    assert projection.version == 1
    actions = list((await session.scalars(select(AuditLog.action))).all())
    assert actions == ["configuration.version_created", "configuration.activated"]
