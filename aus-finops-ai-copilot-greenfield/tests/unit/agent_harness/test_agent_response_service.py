from uuid import uuid4

import pytest
from sqlalchemy import select

from apps.api.app.models.conversation import ConversationMessage, MessageRole, RunOperation
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.models.security import AuditLog
from apps.api.app.services.agent_response_service import (
    AgentResponseCitationError,
    AgentResponseService,
)
from apps.api.app.services.conversation_service import ProtectedMessageContent
from packages.schemas.agent_output_types import CaseQaAgentOutput, CitedAnswerPart
from packages.schemas.agent_types import AgentName, AgentResultStatus
from tests.unit.agent_harness.test_harness_services import _run_and_context


class MessageProtector:
    def protect(self, *, tenant_id, plaintext: str) -> ProtectedMessageContent:
        return ProtectedMessageContent(ciphertext=f"sealed:{plaintext}", key_ref=f"key:{tenant_id}")


def _no_answer() -> CaseQaAgentOutput:
    return CaseQaAgentOutput(
        parts=(CitedAnswerPart(text="No verified answer is available.", citation_refs=(), fact_status="no_answer"),),
        gap_codes=("insufficient_evidence",),
        suggested_next_actions=(),
        status=AgentResultStatus.COMPLETED,
    )


@pytest.mark.asyncio
async def test_response_service_encrypts_and_idempotently_replays_a_qa_answer(session) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)

    service = AgentResponseService(session, message_protector=MessageProtector())
    first = await service.append_case_qa_response(
        context=context, output=_no_answer(), operation_id=context.operation_id
    )
    replay = await service.append_case_qa_response(
        context=context, output=_no_answer(), operation_id=context.operation_id
    )

    assert replay == first
    messages = list(
        await session.scalars(
            select(ConversationMessage).where(ConversationMessage.message_type == "case_qa_answer")
        )
    )
    assert len(messages) == 1
    assert messages[0].role == MessageRole.ASSISTANT.value
    assert messages[0].content_ciphertext.startswith("sealed:")
    operations = list(await session.scalars(select(RunOperation).where(RunOperation.run_id == context.run_id)))
    assert [(item.node_id, item.operation_key, item.result_id) for item in operations] == [
        ("case_qa", "case_qa_response", first.message_id)
    ]
    audits = list(await session.scalars(select(AuditLog).where(AuditLog.action == "case_qa.answer_persisted")))
    assert len(audits) == 1
    assert "No verified answer" not in str(audits[0].metadata_json)


@pytest.mark.asyncio
async def test_response_service_requires_active_case_evidence_for_grounded_citations(session) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
    output = CaseQaAgentOutput(
        parts=(
            CitedAnswerPart(
                text="The requested amount is recorded.",
                citation_refs=(f"evidence:{uuid4()}",),
                fact_status="verified",
            ),
        ),
        gap_codes=(),
        suggested_next_actions=(),
        status=AgentResultStatus.COMPLETED,
    )

    with pytest.raises(AgentResponseCitationError, match="not active Evidence"):
        await AgentResponseService(session, message_protector=MessageProtector()).append_case_qa_response(
            context=context, output=output, operation_id=context.operation_id
        )

    assert not list(await session.scalars(select(EvidenceItem)))
