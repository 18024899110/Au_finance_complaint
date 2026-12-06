from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
from apps.api.app.services.run_operation_service import (
    DomainResultRef,
    RunOperationScopeError,
    RunOperationService,
)


async def _create_running_run(session: AsyncSession) -> tuple[UUID, UUID]:
    async with session.begin():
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
async def test_run_operation_replay_returns_the_committed_result_without_second_callback(
    session: AsyncSession,
) -> None:
    tenant_id, run_id = await _create_running_run(session)
    result = DomainResultRef("evidence_item", uuid4(), 1)
    callback_count = 0

    async def write_domain_result() -> DomainResultRef:
        nonlocal callback_count
        callback_count += 1
        return result

    service = RunOperationService(session)
    first = await service.execute_once(
        tenant_id=tenant_id,
        run_id=run_id,
        node_id="case_facts",
        operation_key="write-fact:source-1",
        operation=write_domain_result,
    )
    replay = await service.execute_once(
        tenant_id=tenant_id,
        run_id=run_id,
        node_id="case_facts",
        operation_key="write-fact:source-1",
        operation=write_domain_result,
    )

    assert first == result
    assert replay == result
    assert callback_count == 1
    records = list(await session.scalars(select(RunOperation).where(RunOperation.run_id == run_id)))
    assert [(record.node_id, record.operation_key, record.status) for record in records] == [
        ("case_facts", "write-fact:source-1", "completed")
    ]


@pytest.mark.asyncio
async def test_run_operation_rejects_a_run_outside_the_trusted_tenant_scope(
    session: AsyncSession,
) -> None:
    _, run_id = await _create_running_run(session)
    callback_called = False

    async def callback() -> DomainResultRef:
        nonlocal callback_called
        callback_called = True
        return DomainResultRef("evidence_item", uuid4(), 1)

    with pytest.raises(RunOperationScopeError, match="not available in this tenant"):
        await RunOperationService(session).execute_once(
            tenant_id=uuid4(),
            run_id=run_id,
            node_id="case_facts",
            operation_key="write-fact:source-1",
            operation=callback,
        )

    assert not callback_called


@pytest.mark.asyncio
async def test_failed_callback_leaves_no_completed_operation_for_the_next_safe_attempt(
    session: AsyncSession,
) -> None:
    tenant_id, run_id = await _create_running_run(session)

    async def failed_callback() -> DomainResultRef:
        raise RuntimeError("domain_write_failed")

    service = RunOperationService(session)
    with pytest.raises(RuntimeError, match="domain_write_failed"):
        await service.execute_once(
            tenant_id=tenant_id,
            run_id=run_id,
            node_id="case_facts",
            operation_key="write-fact:source-1",
            operation=failed_callback,
        )

    successful = DomainResultRef("evidence_item", uuid4(), 1)

    async def successful_callback() -> DomainResultRef:
        return successful

    assert (
        await service.execute_once(
            tenant_id=tenant_id,
            run_id=run_id,
            node_id="case_facts",
            operation_key="write-fact:source-1",
            operation=successful_callback,
        )
    ) == successful
