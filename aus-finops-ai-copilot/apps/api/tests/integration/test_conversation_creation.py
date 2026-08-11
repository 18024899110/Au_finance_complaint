from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import pytest
from app.models.case import Case
from app.models.conversation import Conversation
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.cases import CaseCreateRequest
from app.security.types import ActorType, AuthorizedActor, HumanRole
from app.services.case_service import CaseService
from app.services.conversation_service import ConversationService
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.integration.test_audit_immutability import _database_url
from tests.integration.test_audit_immutability import (
    migrated_database as audit_migrated_database,
)

pytestmark = [pytest.mark.integration, pytest.mark.postgres]


@pytest.fixture(name="migrated_database")
def _migrated_database_fixture() -> None:
    yield from audit_migrated_database.__wrapped__()


def _actor(*, tenant_id: UUID, user_id: UUID) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=user_id,
        actor_type=ActorType.HUMAN,
        user_id=user_id,
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({HumanRole.CASE_HANDLER}),
        direct_permissions=frozenset(),
        correlation_id="conversation-creation-test",
    )


async def _seed_open_case(session: AsyncSession) -> tuple[UUID, UUID, UUID]:
    tenant_id, user_id, case_id = uuid4(), uuid4(), uuid4()
    session.add_all(
        [
            Tenant(tenant_id=tenant_id, name=f"conversation-creation-{tenant_id}"),
            User(user_id=user_id, email=f"{user_id}@example.test", full_name="Conversation creation user"),
        ]
    )
    await session.flush()
    session.add(
        Case(
            case_id=case_id,
            tenant_id=tenant_id,
            complaint_text="Synthetic open Case for Conversation migration",
            complaint_channel="email",
            product_area="other",
            created_by=user_id,
        )
    )
    await session.flush()
    return tenant_id, user_id, case_id


def test_concurrent_open_case_migration_creates_one_conversation(migrated_database: None) -> None:
    async def scenario() -> None:
        engine = create_async_engine(_database_url())
        try:
            async with AsyncSession(engine) as session:
                tenant_id, user_id, case_id = await _seed_open_case(session)
                await session.commit()

            async def ensure() -> UUID:
                async with AsyncSession(engine) as session, session.begin():
                    reference = await ConversationService(session).ensure_for_open_case(
                        actor=_actor(tenant_id=tenant_id, user_id=user_id), case_id=case_id
                    )
                    return reference.conversation_id

            first, second = await asyncio.gather(ensure(), ensure())
            assert first == second

            async with AsyncSession(engine) as session:
                count = await session.scalar(
                    select(func.count()).select_from(Conversation).where(Conversation.case_id == case_id)
                )
                assert count == 1
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_case_service_creates_conversation_in_its_uncommitted_transaction(migrated_database: None) -> None:
    async def scenario() -> None:
        engine = create_async_engine(_database_url())
        tenant_id, user_id = uuid4(), uuid4()
        try:
            async with AsyncSession(engine) as session:
                session.add_all(
                    [
                        Tenant(tenant_id=tenant_id, name=f"case-service-conversation-{tenant_id}"),
                        User(user_id=user_id, email=f"{user_id}@example.test", full_name="Case service user"),
                    ]
                )
                await session.flush()
                case = await CaseService(session).create_case(
                    actor=_actor(tenant_id=tenant_id, user_id=user_id),
                    payload=CaseCreateRequest(
                        complaint_text="Synthetic new Case must receive a Conversation.",
                        complaint_channel="email",
                        product_area="other",
                    ),
                )
                conversation = await session.scalar(
                    select(Conversation).where(Conversation.case_id == case.case_id)
                )
                assert conversation is not None
        finally:
            await engine.dispose()

    asyncio.run(scenario())
