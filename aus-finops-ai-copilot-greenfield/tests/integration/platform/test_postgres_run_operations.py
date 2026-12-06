import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.models.conversation import (
    AgentRun,
    AgentRunStatus,
    Case,
    Conversation,
    ConversationMessage,
    ConversationTurn,
    MessageRole,
    RunOperation,
    TurnStatus,
)
from apps.api.app.models.security import Tenant
from apps.api.app.services.run_operation_service import DomainResultRef, RunOperationService


async def _create_running_run(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[UUID, UUID]:
    async with session_factory() as session, session.begin():
        tenant = Tenant()
        session.add(tenant)
        await session.flush()
        case = Case(tenant_id=tenant.tenant_id)
        session.add(case)
        await session.flush()
        conversation = Conversation(tenant_id=tenant.tenant_id, case_id=case.case_id)
        session.add(conversation)
        await session.flush()
        message = ConversationMessage.from_protected_content(
            conversation_id=conversation.conversation_id,
            turn_id=None,
            role=MessageRole.USER,
            content_ciphertext="sealed",
            content_key_ref="test-key",
            content_hash="a" * 64,
            message_type="user_request",
            created_by=None,
            sequence_no=1,
        )
        session.add(message)
        await session.flush()
        turn = ConversationTurn(
            conversation_id=conversation.conversation_id,
            user_message_id=message.message_id,
            turn_type="initial_analysis",
            status=TurnStatus.RUNNING,
            idempotency_key=str(uuid4()),
            request_hash="b" * 64,
        )
        session.add(turn)
        await session.flush()
        run = AgentRun(
            tenant_id=tenant.tenant_id,
            case_id=case.case_id,
            conversation_id=conversation.conversation_id,
            turn_id=turn.turn_id,
            attempt_no=1,
            status=AgentRunStatus.RUNNING,
            checkpoint_thread_id=str(uuid4()),
        )
        session.add(run)
        await session.flush()
        return tenant.tenant_id, run.run_id


@pytest.mark.asyncio
async def test_postgres_replay_after_commit_before_checkpoint_does_not_repeat_domain_callback() -> (
    None
):
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        tenant_id, run_id = await _create_running_run(factory)
        committed_result = DomainResultRef("evidence_item", uuid4(), 1)
        callback_count = 0

        async def domain_write() -> DomainResultRef:
            nonlocal callback_count
            callback_count += 1
            return committed_result

        async with factory() as first_session:
            first_result = await RunOperationService(first_session).execute_once(
                tenant_id=tenant_id,
                run_id=run_id,
                node_id="case_facts",
                operation_key="write-fact:source-1",
                operation=domain_write,
            )
        assert first_result == committed_result

        # Model the process crash after the service transaction committed but before its checkpoint.
        # The recovery Worker gets a fresh session and must use the durable result instead of rerunning.
        async def should_not_run_again() -> DomainResultRef:
            raise AssertionError("replayed domain callback")

        async with factory() as recovery_session:
            replay_result = await RunOperationService(recovery_session).execute_once(
                tenant_id=tenant_id,
                run_id=run_id,
                node_id="case_facts",
                operation_key="write-fact:source-1",
                operation=should_not_run_again,
            )
            records = list(
                await recovery_session.scalars(
                    select(RunOperation).where(RunOperation.run_id == run_id)
                )
            )

        assert replay_result == committed_result
        assert callback_count == 1
        assert len(records) == 1
        assert records[0].result_id == committed_result.result_id
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_rejects_an_operation_with_a_mismatched_tenant_and_run() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        _, run_id = await _create_running_run(factory)
        async with factory() as session:
            other_tenant = Tenant()
            session.add(other_tenant)
            await session.commit()
            session.add(
                RunOperation(
                    tenant_id=other_tenant.tenant_id,
                    run_id=run_id,
                    node_id="case_facts",
                    operation_key="write-fact:source-1",
                    result_type="evidence_item",
                    result_id=uuid4(),
                    result_version=1,
                )
            )
            with pytest.raises(IntegrityError, match="fk_run_operations_tenant_run"):
                await session.flush()
            await session.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_rejects_direct_mutation_of_a_completed_operation() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        tenant_id, run_id = await _create_running_run(factory)

        async def callback() -> DomainResultRef:
            return DomainResultRef("evidence_item", uuid4(), 1)

        async with factory() as session:
            await RunOperationService(session).execute_once(
                tenant_id=tenant_id,
                run_id=run_id,
                node_id="case_facts",
                operation_key="write-fact:source-1",
                operation=callback,
            )

        async with factory() as session:
            with pytest.raises(DBAPIError, match="run_operations are immutable"):
                await session.execute(
                    text(
                        "UPDATE run_operations SET result_type = 'changed' "
                        "WHERE run_id = CAST(:run_id AS uuid)"
                    ),
                    {"run_id": str(run_id)},
                )
            await session.rollback()
    finally:
        await engine.dispose()
