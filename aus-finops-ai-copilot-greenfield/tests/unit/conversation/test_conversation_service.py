from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import CaseAttachment
from apps.api.app.models.conversation import (
    AgentRun,
    ConversationMessage,
    ConversationTurn,
    OutboxEvent,
)
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService, ResourceNotFound
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import HumanRole, ResourceType
from apps.api.app.services.case_run_precondition_service import CaseRunPreconditionsFailed
from apps.api.app.services.conversation_service import (
    ConversationBusyError,
    ConversationService,
    IdempotencyConflictError,
    MessageProtectionUnavailableError,
    ProtectedMessageContent,
    TurnRequest,
)


@pytest.fixture
async def session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


class TestMessageProtector:
    def protect(self, *, tenant_id: UUID, plaintext: str) -> ProtectedMessageContent:
        return ProtectedMessageContent(ciphertext=f"ciphertext:{len(plaintext)}", key_ref="test-key")


class ActiveCapabilityService:
    async def require_interactive_snapshot(self, *, tenant_id: UUID) -> None:
        return None


def service_for(session: AsyncSession, authorization: AuthorizationService) -> ConversationService:
    return ConversationService(
        session, authorization, TestMessageProtector(), ActiveCapabilityService()
    )


async def make_actor_and_conversation(session: AsyncSession, *, grant_case_run: bool = True):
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
    await session.commit()
    authorization = AuthorizationService(SecurityRepository(session))
    actor = await authorization.resolve_human_actor(
        user_id=user.user_id, tenant_id=tenant.tenant_id, correlation_id="conversation-test"
    )
    await session.commit()
    service = service_for(session, authorization)
    case, conversation = await service.create_case_with_primary_conversation(actor=actor)
    if grant_case_run:
        session.add(
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case.case_id,
                permission=Permission.CASE_RUN.value,
            )
        )
    await session.commit()
    return actor, conversation, service


@pytest.mark.asyncio
async def test_accept_turn_creates_message_turn_run_and_outbox_in_one_result(
    session: AsyncSession,
) -> None:
    actor, conversation, service = await make_actor_and_conversation(session)
    accepted = await service.accept_turn(
        actor=actor,
        request=TurnRequest(
            conversation_id=conversation.conversation_id,
            turn_type="initial_run",
            user_content="Please prepare a response.",
            idempotency_key="request-1",
        ),
    )

    assert not accepted.was_duplicate
    assert accepted.message.turn_id == accepted.turn.turn_id
    assert accepted.message.content_ciphertext != "Please prepare a response."
    assert accepted.message.content_key_ref == "test-key"
    assert accepted.run.turn_id == accepted.turn.turn_id
    assert accepted.run.checkpoint_thread_id == str(accepted.run.run_id)
    assert accepted.outbox_event.event_type == "agent.run.requested"
    assert accepted.outbox_event.reference_type == "agent_run"
    assert accepted.outbox_event.reference_id == accepted.run.run_id
    assert accepted.outbox_event.routing_key == "agent_interactive"


@pytest.mark.asyncio
async def test_duplicate_request_returns_the_original_turn_without_extra_rows(
    session: AsyncSession,
) -> None:
    actor, conversation, service = await make_actor_and_conversation(session)
    request = TurnRequest(
        conversation_id=conversation.conversation_id,
        turn_type="initial_run",
        user_content="Please prepare a response.",
        idempotency_key="request-1",
    )
    first = await service.accept_turn(actor=actor, request=request)
    duplicate = await service.accept_turn(actor=actor, request=request)

    assert duplicate.was_duplicate
    assert duplicate.turn.turn_id == first.turn.turn_id
    assert await session.scalar(select(func.count()).select_from(ConversationMessage)) == 1
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    assert await session.scalar(select(func.count()).select_from(AgentRun)) == 1
    assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 1


@pytest.mark.asyncio
async def test_idempotency_key_cannot_be_reused_for_different_content(session: AsyncSession) -> None:
    actor, conversation, service = await make_actor_and_conversation(session)
    await service.accept_turn(
        actor=actor,
        request=TurnRequest(
            conversation_id=conversation.conversation_id,
            turn_type="initial_run",
            user_content="First request",
            idempotency_key="request-1",
        ),
    )

    with pytest.raises(IdempotencyConflictError):
        await service.accept_turn(
            actor=actor,
            request=TurnRequest(
                conversation_id=conversation.conversation_id,
                turn_type="initial_run",
                user_content="Different request",
                idempotency_key="request-1",
            ),
        )


@pytest.mark.asyncio
async def test_active_turn_database_constraint_rejects_a_second_request(session: AsyncSession) -> None:
    actor, conversation, service = await make_actor_and_conversation(session)
    await service.accept_turn(
        actor=actor,
        request=TurnRequest(
            conversation_id=conversation.conversation_id,
            turn_type="initial_run",
            user_content="First request",
            idempotency_key="request-1",
        ),
    )

    with pytest.raises(ConversationBusyError):
        await service.accept_turn(
            actor=actor,
            request=TurnRequest(
                conversation_id=conversation.conversation_id,
                turn_type="case_question",
                user_content="A second request",
                idempotency_key="request-2",
            ),
        )


@pytest.mark.asyncio
async def test_transaction_rollback_leaves_no_partial_turn_bundle(session: AsyncSession) -> None:
    actor, conversation, service = await make_actor_and_conversation(session)
    request = TurnRequest(
        conversation_id=conversation.conversation_id,
        turn_type="initial_run",
        user_content="This transaction will abort",
        idempotency_key="request-rollback",
    )

    with pytest.raises(RuntimeError, match="abort"):
        async with session.begin():
            await service._accept_turn_in_transaction(
                actor=actor, request=request, request_hash=request.request_hash()
            )
            raise RuntimeError("abort")

    assert await session.scalar(select(func.count()).select_from(ConversationMessage)) == 0
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 0
    assert await session.scalar(select(func.count()).select_from(AgentRun)) == 0
    assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 0


@pytest.mark.asyncio
async def test_messages_are_append_only_in_the_orm(session: AsyncSession) -> None:
    actor, conversation, service = await make_actor_and_conversation(session)
    accepted = await service.accept_turn(
        actor=actor,
        request=TurnRequest(
            conversation_id=conversation.conversation_id,
            turn_type="initial_run",
            user_content="Original",
            idempotency_key="request-1",
        ),
    )
    accepted.message.content_ciphertext = "mutated"

    with pytest.raises(ValueError, match="append-only"):
        await session.flush()


@pytest.mark.asyncio
async def test_turn_acceptance_fails_closed_without_message_protection(session: AsyncSession) -> None:
    actor, conversation, _ = await make_actor_and_conversation(session)
    service = ConversationService(
        session,
        AuthorizationService(SecurityRepository(session)),
        message_protector=None,
        capability_service=ActiveCapabilityService(),
    )

    with pytest.raises(MessageProtectionUnavailableError):
        await service.accept_turn(
            actor=actor,
            request=TurnRequest(
                conversation_id=conversation.conversation_id,
                turn_type="initial_run",
                user_content="No plaintext fallback",
                idempotency_key="missing-protector",
            ),
        )


@pytest.mark.asyncio
async def test_turn_acceptance_fails_closed_without_an_active_agent_capability(
    session: AsyncSession,
) -> None:
    actor, conversation, _ = await make_actor_and_conversation(session)
    service = ConversationService(
        session,
        AuthorizationService(SecurityRepository(session)),
        TestMessageProtector(),
    )

    with pytest.raises(LookupError, match="agent_harness_inactive"):
        await service.accept_turn(
            actor=actor,
            request=TurnRequest(
                conversation_id=conversation.conversation_id,
                turn_type="initial_run",
                user_content="Do not persist this request.",
                idempotency_key="inactive-agent-capability",
            ),
        )

    assert await session.scalar(select(func.count()).select_from(ConversationMessage)) == 0
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 0
    assert await session.scalar(select(func.count()).select_from(AgentRun)) == 0
    assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 0


@pytest.mark.asyncio
async def test_turn_acceptance_requires_a_case_run_resource_grant(session: AsyncSession) -> None:
    actor, conversation, service = await make_actor_and_conversation(session, grant_case_run=False)

    with pytest.raises(ResourceNotFound):
        await service.accept_turn(
            actor=actor,
            request=TurnRequest(
                conversation_id=conversation.conversation_id,
                turn_type="initial_run",
                user_content="Missing Case scope",
                idempotency_key="missing-case-grant",
            ),
        )


@pytest.mark.asyncio
async def test_turn_acceptance_rejects_a_case_with_an_unready_active_attachment(
    session: AsyncSession,
) -> None:
    actor, conversation, service = await make_actor_and_conversation(session)
    session.add(
        CaseAttachment(
            tenant_id=actor.tenant_id,
            case_id=conversation.case_id,
            source_id=uuid4(),
            processing_status="indexing",
            client_request_id=uuid4().hex,
        )
    )
    await session.commit()

    with pytest.raises(CaseRunPreconditionsFailed) as error:
        await service.accept_turn(
            actor=actor,
            request=TurnRequest(
                conversation_id=conversation.conversation_id,
                turn_type="initial_run",
                user_content="Do not persist this request.",
                idempotency_key="blocked-attachment",
            ),
        )

    assert error.value.result.blockers[0].code == "attachment_processing"
    assert await session.scalar(select(func.count()).select_from(ConversationMessage)) == 0
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 0
    assert await session.scalar(select(func.count()).select_from(AgentRun)) == 0
    assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 0
