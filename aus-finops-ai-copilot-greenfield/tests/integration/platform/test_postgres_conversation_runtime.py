import asyncio
import os
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.models.conversation import (
    Conversation,
    ConversationMessage,
    ConversationTurn,
    MessageRole,
)
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import HumanRole, ResourceType
from apps.api.app.services.conversation_service import (
    ConversationBusyError,
    ConversationService,
    ProtectedMessageContent,
    TurnRequest,
)
from tests.support.agent_harness import ActiveCapabilityService


class TestMessageProtector:
    def protect(self, *, tenant_id, plaintext: str) -> ProtectedMessageContent:
        return ProtectedMessageContent(ciphertext=f"ciphertext:{len(plaintext)}", key_ref="test-key")


@pytest.mark.asyncio
async def test_postgres_allows_only_one_active_turn_and_preserves_message_history() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as setup_session:
            tenant = Tenant()
            user = User()
            setup_session.add_all([tenant, user])
            await setup_session.flush()
            membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
            setup_session.add(membership)
            await setup_session.flush()
            setup_session.add(
                MembershipRoleAssignment(
                    membership_id=membership.membership_id,
                    role=HumanRole.CASE_HANDLER.value,
                )
            )
            await setup_session.commit()
            authorization = AuthorizationService(SecurityRepository(setup_session))
            actor = await authorization.resolve_human_actor(
                user_id=user.user_id,
                tenant_id=tenant.tenant_id,
                correlation_id="postgres-conversation-test",
            )
            await setup_session.commit()
            create_service = ConversationService(
                setup_session,
                authorization,
                TestMessageProtector(),
                ActiveCapabilityService(),
            )
            case, conversation = await create_service.create_case_with_primary_conversation(actor=actor)
            setup_session.add(
                ResourcePermissionGrant(
                    membership_id=membership.membership_id,
                    resource_type=ResourceType.CASE.value,
                    resource_id=case.case_id,
                    permission=Permission.CASE_RUN.value,
                )
            )
            await setup_session.commit()

        async def submit(key: str):
            async with factory() as session:
                service = ConversationService(
                    session,
                    AuthorizationService(SecurityRepository(session)),
                    TestMessageProtector(),
                    ActiveCapabilityService(),
                )
                return await service.accept_turn(
                    actor=actor,
                    request=TurnRequest(
                        conversation_id=conversation.conversation_id,
                        turn_type="initial_run",
                        user_content=key,
                        idempotency_key=key,
                    ),
                )

        results = await asyncio.gather(submit("request-a"), submit("request-b"), return_exceptions=True)
        accepted = [result for result in results if not isinstance(result, BaseException)]
        rejected = [result for result in results if isinstance(result, BaseException)]
        assert len(accepted) == 1
        assert len(rejected) == 1
        assert isinstance(rejected[0], ConversationBusyError)

        async with factory() as verify_session:
            turn = (
                await verify_session.execute(
                    select(ConversationTurn).where(
                        ConversationTurn.conversation_id == conversation.conversation_id
                    )
                )
            ).scalar_one()
            turn_id = turn.turn_id
            user_message_id = turn.user_message_id
            second_message = ConversationMessage.from_protected_content(
                conversation_id=conversation.conversation_id,
                turn_id=uuid4(),
                role=MessageRole.USER,
                content_ciphertext="ciphertext:direct",
                content_key_ref="test-key",
                content_hash="b" * 64,
                message_type="user_request",
                created_by=actor.user_id,
                sequence_no=2,
            )
            verify_session.add(second_message)
            await verify_session.flush()
            verify_session.add(
                ConversationTurn(
                    turn_id=second_message.turn_id,
                    conversation_id=conversation.conversation_id,
                    user_message_id=second_message.message_id,
                    turn_type="case_question",
                    idempotency_key="direct-index-check",
                    request_hash="a" * 64,
                )
            )
            with pytest.raises(IntegrityError, match="uq_active_turn_per_conversation"):
                await verify_session.flush()
            await verify_session.rollback()
            assert (
                await verify_session.scalar(
                    select(Conversation.active_turn_id).where(
                        Conversation.conversation_id == conversation.conversation_id
                    )
                )
            ) == turn_id
            with pytest.raises(DBAPIError, match="append-only"):
                await verify_session.execute(
                    text(
                        "UPDATE conversation_messages "
                        "SET content_ciphertext = 'mutated' WHERE message_id = :message_id"
                    ),
                    {"message_id": user_message_id},
                )
            await verify_session.rollback()
    finally:
        await engine.dispose()
