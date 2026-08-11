from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from app.models.case import Case
from app.models.conversation import Conversation, ConversationMessage, ConversationTurn
from app.models.runtime import AgentRun, OutboxEvent
from app.models.tenant import Tenant
from app.models.user import User
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.outbox_repository import OutboxRepository
from app.repositories.runtime_repository import RunRepository
from packages.schemas.runtime_types import (
    MessageRole,
    MessageType,
    OutboxStatus,
    RunStatus,
    TurnStatus,
    TurnType,
)
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.integration.test_audit_immutability import _database_url
from tests.integration.test_audit_immutability import (
    migrated_database as audit_migrated_database,
)

pytestmark = [pytest.mark.integration, pytest.mark.postgres]


@pytest.fixture(name="migrated_database")
def _migrated_database_fixture() -> None:
    yield from audit_migrated_database.__wrapped__()


async def _seed_conversation(session: AsyncSession) -> tuple[UUID, UUID, UUID, UUID]:
    tenant_id, user_id, case_id, conversation_id = uuid4(), uuid4(), uuid4(), uuid4()
    session.add_all(
        [
            Tenant(tenant_id=tenant_id, name=f"runtime-repository-{tenant_id}"),
            User(user_id=user_id, email=f"{user_id}@example.test", full_name="Runtime user"),
        ]
    )
    await session.flush()
    session.add(
        Case(
            case_id=case_id,
            tenant_id=tenant_id,
            complaint_text="Synthetic repository fixture",
            complaint_channel="email",
            product_area="other",
            created_by=user_id,
        )
    )
    await session.flush()
    session.add(Conversation(conversation_id=conversation_id, tenant_id=tenant_id, case_id=case_id))
    await session.flush()
    return tenant_id, user_id, case_id, conversation_id


async def _seed_run(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    case_id: UUID,
    conversation_id: UUID,
) -> AgentRun:
    message = ConversationMessage(
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        role=MessageRole.USER.value,
        message_type=MessageType.USER_REQUEST.value,
        content_ciphertext=b"message",
        content_nonce=b"nonce",
        content_key_version="test-key-v1",
        content_fingerprint="a" * 64,
        created_by=user_id,
        sequence_no=1,
    )
    session.add(message)
    await session.flush()
    turn = ConversationTurn(
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        user_message_id=message.message_id,
        turn_type=TurnType.CASE_QUESTION.value,
        status=TurnStatus.ACCEPTED.value,
        client_request_id=uuid4(),
    )
    session.add(turn)
    await session.flush()
    run_id = uuid4()
    run = AgentRun(
        run_id=run_id,
        tenant_id=tenant_id,
        case_id=case_id,
        conversation_id=conversation_id,
        turn_id=turn.turn_id,
        attempt_no=1,
        client_request_id=uuid4(),
        status=RunStatus.QUEUED.value,
        turn_type=TurnType.CASE_QUESTION.value,
        checkpoint_thread_id=str(run_id),
        triggered_by_user_id=user_id,
        actor_roles_snapshot=[],
    )
    session.add(run)
    await session.flush()
    return run


def test_conversation_repository_is_tenant_scoped_and_sequences_are_atomic(
    migrated_database: None,
) -> None:
    async def scenario() -> None:
        engine = create_async_engine(_database_url())
        try:
            async with AsyncSession(engine, expire_on_commit=False) as setup_session:
                tenant_id, _, case_id, conversation_id = await _seed_conversation(setup_session)
                await setup_session.commit()

            async with AsyncSession(engine, expire_on_commit=False) as read_session:
                repository = ConversationRepository(read_session)
                locked = await repository.get_for_case(
                    tenant_id=tenant_id, case_id=case_id, for_update=True
                )
                assert locked is not None
                assert locked.conversation_id == conversation_id
                assert (
                    await repository.get_for_case(
                        tenant_id=uuid4(), case_id=case_id, for_update=False
                    )
                    is None
                )

            async def reserve() -> int:
                async with AsyncSession(engine, expire_on_commit=False) as session, session.begin():
                    return await ConversationRepository(session).reserve_message_sequence(
                        tenant_id=tenant_id, conversation_id=conversation_id
                    )

            assert set(await asyncio.gather(reserve(), reserve())) == {1, 2}
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_run_repository_uses_versioned_compare_and_swap(migrated_database: None) -> None:
    async def scenario() -> None:
        engine = create_async_engine(_database_url())
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                tenant_id, user_id, case_id, conversation_id = await _seed_conversation(session)
                run = await _seed_run(
                    session,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    case_id=case_id,
                    conversation_id=conversation_id,
                )
                await session.commit()

                repository = RunRepository(session)
                claimed = await repository.compare_and_swap_status(
                    tenant_id=tenant_id,
                    run_id=run.run_id,
                    expected_version=1,
                    current_status=RunStatus.QUEUED,
                    target_status=RunStatus.LEASED,
                    values={
                        "lease_owner": "test-worker",
                        "lease_expires_at": datetime.now(UTC) + timedelta(minutes=1),
                    },
                )
                assert claimed is not None
                assert claimed.version == 2
                assert claimed.status == RunStatus.LEASED.value
                assert (
                    await repository.compare_and_swap_status(
                        tenant_id=tenant_id,
                        run_id=run.run_id,
                        expected_version=1,
                        current_status=RunStatus.QUEUED,
                        target_status=RunStatus.LEASED,
                        values={"lease_owner": "losing-worker"},
                    )
                    is None
                )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_outbox_repository_skips_locked_rows_recovers_expired_leases_and_is_tenant_fair(
    migrated_database: None,
) -> None:
    async def scenario() -> None:
        engine = create_async_engine(_database_url())
        now = datetime.now(UTC)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                first_tenant, _, _, _ = await _seed_conversation(session)
                second_tenant, _, _, _ = await _seed_conversation(session)
                events = [
                    OutboxEvent(
                        tenant_id=first_tenant,
                        aggregate_type="agent_run",
                        aggregate_id=uuid4(),
                        event_type="agent.run.requested",
                        reference_type="agent_run",
                        reference_id=uuid4(),
                        routing_key="agent_interactive",
                        idempotency_key=f"first-{index}",
                        available_at=now - timedelta(seconds=index),
                        status=OutboxStatus.PENDING.value,
                    )
                    for index in range(2)
                ]
                events.extend(
                    [
                        OutboxEvent(
                            tenant_id=second_tenant,
                            aggregate_type="agent_run",
                            aggregate_id=uuid4(),
                            event_type="agent.run.requested",
                            reference_type="agent_run",
                            reference_id=uuid4(),
                            routing_key="agent_interactive",
                            idempotency_key="second-tenant",
                            available_at=now,
                            status=OutboxStatus.PENDING.value,
                        ),
                        OutboxEvent(
                            tenant_id=second_tenant,
                            aggregate_type="agent_run",
                            aggregate_id=uuid4(),
                            event_type="agent.run.requested",
                            reference_type="agent_run",
                            reference_id=uuid4(),
                            routing_key="agent_interactive",
                            idempotency_key="expired-lease",
                            available_at=now - timedelta(minutes=1),
                            status=OutboxStatus.LEASED.value,
                            lease_owner="dead-dispatcher",
                            lease_expires_at=now - timedelta(seconds=1),
                        ),
                        OutboxEvent(
                            tenant_id=second_tenant,
                            aggregate_type="agent_run",
                            aggregate_id=uuid4(),
                            event_type="agent.run.requested",
                            reference_type="agent_run",
                            reference_id=uuid4(),
                            routing_key="agent_interactive",
                            idempotency_key="active-lease",
                            available_at=now - timedelta(minutes=1),
                            status=OutboxStatus.LEASED.value,
                            lease_owner="active-dispatcher",
                            lease_expires_at=now + timedelta(minutes=1),
                        ),
                    ]
                )
                session.add_all(events)
                await session.commit()

            async with AsyncSession(engine, expire_on_commit=False) as first_session, first_session.begin():
                first_claim = await OutboxRepository(first_session).lease_batch(
                    dispatcher_id="first-dispatcher",
                    now=now,
                    lease_until=now + timedelta(minutes=1),
                    batch_size=1,
                )
                assert len(first_claim) == 1
                async with AsyncSession(
                    engine, expire_on_commit=False
                ) as second_session, second_session.begin():
                    second_claim = await OutboxRepository(second_session).lease_batch(
                        dispatcher_id="second-dispatcher",
                        now=now,
                        lease_until=now + timedelta(minutes=1),
                        batch_size=3,
                    )
                    claimed_ids = {event.outbox_event_id for event in second_claim}
                    assert first_claim[0].outbox_event_id not in claimed_ids
                    assert "expired-lease" in {
                        event.idempotency_key for event in [*first_claim, *second_claim]
                    }

            async with AsyncSession(engine, expire_on_commit=False) as fair_session, fair_session.begin():
                fair_claim = await OutboxRepository(fair_session).lease_batch(
                    dispatcher_id="fair-dispatcher",
                    now=now + timedelta(minutes=2),
                    lease_until=now + timedelta(minutes=3),
                    batch_size=2,
                )
                assert {event.tenant_id for event in fair_claim} == {first_tenant, second_tenant}
        finally:
            await engine.dispose()

    asyncio.run(scenario())
