from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import ConversationSummary
from apps.api.app.models.conversation import (
    AgentRun,
    AgentRunStatus,
    Conversation,
    ConversationMessage,
    ConversationTurn,
    MessageRole,
    TurnStatus,
)
from apps.api.app.repositories.agent_harness_repository import HarnessConflictError
from apps.api.app.services.conversation_summary_service import ConversationSummaryService
from packages.agent_harness.conversation_compaction import (
    ConversationSummaryProposal,
    FernetSummaryPayloadProtector,
    StructuredConversationSummary,
    SummaryStatement,
    canonical_structured_summary,
)
from packages.schemas.agent_types import AgentName
from tests.unit.agent_harness.test_harness_services import _run_and_context


def _protector() -> FernetSummaryPayloadProtector:
    return FernetSummaryPayloadProtector(
        key=Fernet.generate_key().decode("ascii"), key_ref="test-summary-key-v1"
    )


def _proposal(*, first_id, last_id, expected_cursor: int = 0) -> ConversationSummaryProposal:
    return ConversationSummaryProposal(
        expected_summary_cursor=expected_cursor,
        first_sequence_no=1,
        last_sequence_no=2,
        structured=StructuredConversationSummary(
            user_goals=("Answer the customer's current question.",),
            decisions=(
                SummaryStatement(
                    text="The customer requested an explanation.",
                    source_message_ids=(first_id,),
                ),
            ),
            open_questions=(
                SummaryStatement(
                    text="Whether a response draft is needed remains open.",
                    source_message_ids=(last_id,),
                ),
            ),
        ),
        natural_summary="The customer asked for an explanation and no draft was created.",
    )


async def _completed_context_with_messages(session: AsyncSession):
    context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
    run = await session.get(AgentRun, context.run_id)
    assert run is not None
    run.status = AgentRunStatus.COMPLETED
    turn = await session.get(ConversationTurn, context.turn_id)
    assert turn is not None
    turn.status = TurnStatus.COMPLETED
    turn.terminal_run_id = context.run_id
    first = await session.scalar(
        select(ConversationMessage).where(
            ConversationMessage.conversation_id == context.conversation_id,
            ConversationMessage.sequence_no == 1,
        )
    )
    assert first is not None
    second = ConversationMessage.from_protected_content(
        conversation_id=context.conversation_id,
        turn_id=context.turn_id,
        role=MessageRole.ASSISTANT,
        content_ciphertext="sealed-second-message",
        content_key_ref="test-key",
        content_hash="b" * 64,
        message_type="assistant_response",
        created_by=None,
        sequence_no=2,
    )
    session.add(second)
    await session.flush()
    return context, first, second


@pytest.mark.asyncio
async def test_summary_service_encrypts_complete_message_range_and_advances_cursor(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, first, second = await _completed_context_with_messages(session)
        proposal = _proposal(first_id=first.message_id, last_id=second.message_id)
        protector = _protector()

        summary_ref = await ConversationSummaryService(session, protector=protector).persist(
            context=context, proposal=proposal
        )

        stored = await session.get(ConversationSummary, summary_ref.summary_id)
        assert stored is not None
        assert stored.created_by_run_id == context.run_id
        assert stored.summary_version == 1
        assert stored.source_message_manifest == [
            {"message_id": str(first.message_id), "sequence_no": 1, "content_hash": "a" * 64},
            {"message_id": str(second.message_id), "sequence_no": 2, "content_hash": "b" * 64},
        ]
        assert proposal.natural_summary not in stored.natural_payload_ciphertext
        assert "customer" not in stored.structured_payload_ciphertext.lower()
        assert protector.unprotect(
            tenant_id=context.tenant_id,
            payload=summary_ref.structured_payload,
        ) == canonical_structured_summary(proposal.structured)
        assert protector.unprotect(
            tenant_id=context.tenant_id,
            payload=summary_ref.natural_payload,
        ) == proposal.natural_summary
        conversation = await session.get(Conversation, context.conversation_id)
        assert conversation is not None
        assert (conversation.summary_cursor, conversation.version) == (2, 2)


@pytest.mark.asyncio
async def test_summary_service_rejects_invented_sources_and_preserves_cursor(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, first, second = await _completed_context_with_messages(session)
        proposal = _proposal(first_id=uuid4(), last_id=second.message_id)

        with pytest.raises(HarnessConflictError, match="outside the validated message range"):
            await ConversationSummaryService(session, protector=_protector()).persist(
                context=context, proposal=proposal
            )

        conversation = await session.get(Conversation, context.conversation_id)
        assert conversation is not None
        assert conversation.summary_cursor == 0
        assert await session.scalar(select(ConversationSummary.summary_id)) is None
        assert first.message_id != proposal.structured.decisions[0].source_message_ids[0]


@pytest.mark.asyncio
async def test_summary_service_rejects_stale_cursor_and_non_terminal_run(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, first, second = await _completed_context_with_messages(session)
        conversation = await session.get(Conversation, context.conversation_id)
        assert conversation is not None
        conversation.summary_cursor = 1
        with pytest.raises(HarnessConflictError, match="cursor"):
            await ConversationSummaryService(session, protector=_protector()).persist(
                context=context,
                proposal=_proposal(first_id=first.message_id, last_id=second.message_id),
            )

    async with session.begin():
        context, first, second = await _completed_context_with_messages(session)
        run = await session.get(AgentRun, context.run_id)
        assert run is not None
        run.status = AgentRunStatus.RUNNING
        with pytest.raises(HarnessConflictError, match="completed Run"):
            await ConversationSummaryService(session, protector=_protector()).persist(
                context=context,
                proposal=_proposal(first_id=first.message_id, last_id=second.message_id),
            )


@pytest.mark.asyncio
async def test_summary_service_rejects_a_range_that_cuts_through_a_turn(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, first, second = await _completed_context_with_messages(session)
        third = ConversationMessage.from_protected_content(
            conversation_id=context.conversation_id,
            turn_id=context.turn_id,
            role=MessageRole.ASSISTANT,
            content_ciphertext="sealed-third-message",
            content_key_ref="test-key",
            content_hash="c" * 64,
            message_type="assistant_response",
            created_by=None,
            sequence_no=3,
        )
        session.add(third)
        await session.flush()

        with pytest.raises(HarnessConflictError, match="cuts through a Turn"):
            await ConversationSummaryService(session, protector=_protector()).persist(
                context=context,
                proposal=_proposal(first_id=first.message_id, last_id=second.message_id),
            )


@pytest.mark.asyncio
async def test_summary_service_replay_is_idempotent_but_rejects_changed_output(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, first, second = await _completed_context_with_messages(session)
        proposal = _proposal(first_id=first.message_id, last_id=second.message_id)
        service = ConversationSummaryService(session, protector=_protector())

        initial = await service.persist(context=context, proposal=proposal)
        replay = await service.persist(context=context, proposal=proposal)
        assert replay == initial
        assert len(list(await session.scalars(select(ConversationSummary)))) == 1

        with pytest.raises(HarnessConflictError, match="different conversation summary"):
            await service.persist(
                context=context,
                proposal=proposal.model_copy(
                    update={"natural_summary": "A materially different summary."}
                ),
            )


def test_summary_schema_rejects_domain_mutation_instruction() -> None:
    with pytest.raises(ValueError, match="domain-state changes"):
        StructuredConversationSummary(
            decisions=(
                SummaryStatement(
                    text="Change the evidence status to verified.", source_message_ids=(uuid4(),)
                ),
            )
        )

    with pytest.raises(ValueError, match="domain-state changes"):
        ConversationSummaryProposal(
            expected_summary_cursor=0,
            first_sequence_no=1,
            last_sequence_no=1,
            structured=StructuredConversationSummary(),
            natural_summary="Override the factual verification result.",
        )


def test_summary_payload_cannot_be_decrypted_for_another_tenant() -> None:
    protector = _protector()
    payload = protector.protect(tenant_id=uuid4(), plaintext="sensitive summary")

    with pytest.raises(ValueError, match="tenant"):
        protector.unprotect(tenant_id=uuid4(), payload=payload)
