from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from app.models.case import Case
from app.models.conversation import Conversation
from app.security.types import ActorType, AuthorizedActor, HumanRole
from app.services.conversation_service import ConversationNotAvailableError, ConversationService
from sqlalchemy.ext.asyncio import AsyncSession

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
        correlation_id="conversation-service-test",
    )


@pytest.mark.asyncio
async def test_new_case_creation_is_idempotent_and_rejects_closed_or_cross_tenant_cases(
    migrated_database: None,
) -> None:
    from sqlalchemy.ext.asyncio import create_async_engine

    tenant_id, user_id, case_id = uuid4(), uuid4(), uuid4()
    from app.models.tenant import Tenant
    from app.models.user import User

    engine = create_async_engine(_database_url())
    try:
        async with AsyncSession(engine) as db_session:
            db_session.add_all(
                [
                    Tenant(tenant_id=tenant_id, name=f"conversation-service-{tenant_id}"),
                    User(user_id=user_id, email=f"{user_id}@example.test", full_name="Conversation service user"),
                    Case(
                        case_id=case_id,
                        tenant_id=tenant_id,
                        complaint_text="Synthetic conversation service complaint",
                        complaint_channel="email",
                        product_area="other",
                        created_by=user_id,
                    ),
                ]
            )
            await db_session.flush()

            service = ConversationService(db_session)
            actor = _actor(tenant_id=tenant_id, user_id=user_id)
            created = await service.create_for_new_case(actor=actor, case_id=case_id)
            repeated = await service.create_for_new_case(actor=actor, case_id=case_id)

            assert created.conversation_id == repeated.conversation_id
            assert await db_session.get(Conversation, created.conversation_id) is not None

            case = await db_session.get(Case, case_id)
            assert case is not None
            case.status = "closed"
            await db_session.flush()
            with pytest.raises(ConversationNotAvailableError, match="case_is_closed"):
                await service.ensure_for_open_case(actor=actor, case_id=case_id)

            with pytest.raises(ConversationNotAvailableError, match="case_not_found"):
                await service.create_for_new_case(
                    actor=_actor(tenant_id=uuid4(), user_id=user_id), case_id=case_id
                )
    finally:
        await engine.dispose()
