import os
from collections.abc import AsyncIterator
from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from apps.api.app.schemas.policies import TenantPolicyUploadRequest
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.attachment_object_service import AttachmentObjectService
from apps.api.app.services.tenant_policy_service import PolicyUploadLimits, TenantPolicyService


class _Writer:
    async def write(self, chunk: bytes) -> None:
        _ = chunk

    async def complete(self) -> None:
        return None

    async def abort(self) -> None:
        return None


class _Store:
    async def open_quarantine_writer(self, *, key: str) -> _Writer:
        _ = key
        return _Writer()

    async def mark_upload_committed(self, *, key: str) -> None:
        _ = key


async def _stream() -> AsyncIterator[bytes]:
    yield b"safe policy"


@pytest.mark.asyncio
async def test_postgres_policy_upload_is_one_durable_admission_transaction() -> None:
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
                    text("INSERT INTO tenants (tenant_id, status, created_at) VALUES (:id, 'active', NOW())"),
                    {"id": tenant_id},
                )
                async with AsyncSession(bind=connection, expire_on_commit=False) as session:
                    actor = AuthorizedActor(
                        actor_id=uuid4(),
                        actor_type=ActorType.HUMAN,
                        user_id=uuid4(),
                        tenant_id=tenant_id,
                        membership_id=uuid4(),
                        roles=frozenset({HumanRole.KNOWLEDGE_MANAGER}),
                        direct_permissions=frozenset(),
                        correlation_id="postgres-policy-upload",
                    )
                    result = await TenantPolicyService(
                        session=session,
                        object_service=AttachmentObjectService(_Store()),
                        object_store=_Store(),
                        limits=PolicyUploadLimits(max_file_bytes=100),
                    ).upload(
                        actor=actor,
                        tenant_id=tenant_id,
                        request=TenantPolicyUploadRequest(
                            client_request_id=uuid4(),
                            title="Deposit policy",
                            applicability={
                                "product_area": "deposits",
                                "jurisdiction": "AU",
                                "effective_from": date(2026, 1, 1),
                            },
                            original_filename="never-persisted.pdf",
                            declared_content_type="application/pdf",
                            declared_size_bytes=11,
                        ),
                        stream=_stream(),
                    )
                    counts = (
                        await session.execute(
                            text(
                                "SELECT "
                                "(SELECT count(*) FROM tenant_policy_upload_reservations), "
                                "(SELECT count(*) FROM tenant_policies), "
                                "(SELECT count(*) FROM tenant_policy_versions), "
                                "(SELECT count(*) FROM policy_version_lifecycle_states), "
                                "(SELECT count(*) FROM policy_version_lifecycle_events), "
                                "(SELECT count(*) FROM tenant_policy_processing_jobs), "
                                "(SELECT count(*) FROM outbox_events "
                                "WHERE tenant_id = :tenant_id "
                                "AND event_type = 'policy.processing.requested')"
                            ),
                            {"tenant_id": tenant_id},
                        )
                    ).one()
                    assert result.policy_id is not None
                    assert counts == (1, 1, 1, 1, 1, 1, 1)
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()
