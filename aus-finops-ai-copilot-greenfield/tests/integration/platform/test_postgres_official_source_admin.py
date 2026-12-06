import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from apps.api.app.schemas.official_sources import OfficialSourceProposal
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.official_source_admin_service import OfficialSourceAdminService
from packages.schemas.policy_types import OfficialSourceStatus


def _actor(*, tenant_id: UUID) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({HumanRole.SYSTEM_ADMINISTRATOR}),
        direct_permissions=frozenset(),
        correlation_id="postgres-official-source-admin",
    )


@pytest.mark.asyncio
async def test_postgres_official_source_activation_preserves_append_only_configuration() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")
    engine = create_async_engine(database_url)
    tenant_id = uuid4()
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                await connection.execute(
                    text(
                        "INSERT INTO tenants (tenant_id, status, created_at) "
                        "VALUES (:tenant_id, 'active', NOW())"
                    ),
                    {"tenant_id": tenant_id},
                )
                async with AsyncSession(bind=connection, expire_on_commit=False) as session:
                    proposer, reviewer = _actor(tenant_id=tenant_id), _actor(tenant_id=tenant_id)
                    proposed = await OfficialSourceAdminService(session).propose(
                        actor=proposer,
                        request=OfficialSourceProposal(
                            client_request_id=uuid4(),
                            authority="ASIC",
                            jurisdiction="AU",
                            https_origin="https://www.asic.gov.au",
                            path_prefixes=("/regulatory-resources",),
                            entrypoint_url="https://www.asic.gov.au/regulatory-resources/current.pdf",
                            expected_content_types=("application/pdf",),
                            sync_schedule_ref="official-policy-daily-v1",
                        ),
                    )
                    active = await OfficialSourceAdminService(session).decide(
                        actor=reviewer,
                        source_id=proposed.source_id,
                        decision="approve",
                        expected_version=proposed.version,
                        reason="independent review",
                    )
                    assert active.status is OfficialSourceStatus.ACTIVE
                    assert active.current_config_version_id == proposed.pending_config_version_id
                    with pytest.raises(DBAPIError):
                        async with connection.begin_nested():
                            await connection.execute(
                                text(
                                    "UPDATE official_source_allowlist_versions "
                                    "SET sync_schedule_ref = 'tampered' "
                                    "WHERE allowlist_version_id = :version_id"
                                ),
                                {"version_id": active.current_config_version_id},
                            )
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()
