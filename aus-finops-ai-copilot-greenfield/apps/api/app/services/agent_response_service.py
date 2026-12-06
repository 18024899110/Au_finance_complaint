"""Persist a Case Q&A answer as one encrypted, append-only assistant message."""

from __future__ import annotations

import hashlib
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import AgentRun, ConversationMessage, MessageRole
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.repositories.conversation_repository import ConversationRepository
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.conversation_service import (
    MessageContentProtector,
    MessageProtectionUnavailableError,
)
from apps.api.app.services.run_operation_service import DomainResultRef, RunOperationService
from packages.schemas.agent_output_types import CaseQaAgentOutput
from packages.schemas.agent_types import AgentName, AgentNodeId, AgentResponseRef, TrustedRunContext


class AgentResponseScopeError(LookupError):
    """The response does not belong to the trusted Q&A Run scope."""


class AgentResponseCitationError(ValueError):
    """A grounded Q&A answer names unavailable Case Evidence."""


class AgentResponseService:
    """Commits an answer and its Run operation in the same transaction.

    Assistant bodies are domain records, so they are encrypted at rest.  They are deliberately
    absent from checkpoints, manifests, audit summaries and Run operation records.
    """

    _OPERATION_KEY = "case_qa_response"

    # 1. 输入：调用方传入的 self、session、message_protector。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentResponseService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession, *, message_protector: MessageContentProtector) -> None:
        self._session = session
        self._protector = message_protector
        self._messages = ConversationRepository(session)
        self._operations = RunOperationService(session)
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、context、output、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentResponseService 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentResponseRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def append_case_qa_response(
        self,
        *,
        context: TrustedRunContext,
        output: CaseQaAgentOutput,
        operation_id: UUID,
    ) -> AgentResponseRef:
        self._require_qa_context(context)
        if operation_id != context.operation_id:
            raise AgentResponseScopeError("response operation ID does not match the trusted Run")
        answer_text = _render_answer(output)
        content_hash = hashlib.sha256(answer_text.encode("utf-8")).hexdigest()
        created: AgentResponseRef | None = None

        # 1. 输入：调用方传入的 无显式参数。
        # 2. 逻辑：创建新的领域记录，并遵守 当前模块 所属的业务约束。
        # 3. 输出：返回签名约定的 DomainResultRef；异常场景按调用约定显式失败。
        # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
        async def create() -> DomainResultRef:
            nonlocal created
            run = await self._load_run(context=context)
            await self._validate_citations(context=context, output=output)
            protected = self._protector.protect(tenant_id=context.tenant_id, plaintext=answer_text)
            if not protected.ciphertext or not protected.key_ref:
                raise MessageProtectionUnavailableError(
                    "Message content protection returned an invalid result"
                )
            message = ConversationMessage.from_protected_content(
                conversation_id=run.conversation_id,
                turn_id=run.turn_id,
                role=MessageRole.ASSISTANT,
                content_ciphertext=protected.ciphertext,
                content_key_ref=protected.key_ref,
                content_hash=content_hash,
                message_type="case_qa_answer",
                created_by=None,
                sequence_no=await self._messages.next_message_sequence(
                    conversation_id=run.conversation_id
                ),
            )
            self._session.add(message)
            await self._session.flush()
            created = AgentResponseRef(
                message_id=message.message_id,
                conversation_id=run.conversation_id,
                turn_id=run.turn_id,
                sequence_no=message.sequence_no,
                content_hash=content_hash,
            )
            await self._audit.record(
                AuditEvent(
                    tenant_id=context.tenant_id,
                    actor=_case_qa_actor(context),
                    action="case_qa.answer_persisted",
                    object_type="conversation_message",
                    object_id=str(message.message_id),
                    data_classification="case_metadata",
                    before_summary=None,
                    after_summary={"sequence_no": message.sequence_no},
                    metadata={
                        "run_id": str(context.run_id),
                        "operation_id": str(operation_id),
                        "content_hash": content_hash,
                    },
                )
            )
            return DomainResultRef(
                result_type="qa_answer",
                result_id=message.message_id,
                result_version=message.sequence_no,
            )

        reference = await self._operations.execute_once(
            tenant_id=context.tenant_id,
            run_id=context.run_id,
            node_id=AgentNodeId.CASE_QA.value,
            operation_key=self._OPERATION_KEY,
            operation=create,
        )
        if created is not None:
            return created
        message = await self._load_replayed_message(context=context, message_id=reference.result_id)
        return AgentResponseRef(
            message_id=message.message_id,
            conversation_id=context.conversation_id,
            turn_id=context.turn_id,
            sequence_no=message.sequence_no,
            content_hash=message.content_hash,
        )

    # 1. 输入：调用方传入的 context。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 AgentResponseService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_qa_context(context: TrustedRunContext) -> None:
        if context.agent is not AgentName.CASE_QA or context.node_id is not AgentNodeId.CASE_QA:
            raise AgentResponseScopeError("only Case Q&A may persist a Case Q&A answer")

    # 1. 输入：调用方传入的 self、context。
    # 2. 逻辑：加载持久化或外部数据，并遵守 AgentResponseService 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentRun；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_run(self, *, context: TrustedRunContext) -> AgentRun:
        run = await self._session.scalar(
            select(AgentRun).where(
                AgentRun.tenant_id == context.tenant_id,
                AgentRun.case_id == context.case_id,
                AgentRun.conversation_id == context.conversation_id,
                AgentRun.turn_id == context.turn_id,
                AgentRun.run_id == context.run_id,
            )
        )
        if run is None:
            raise AgentResponseScopeError("Run is outside the trusted Case scope")
        return run

    # 1. 输入：调用方传入的 self、context、output。
    # 2. 逻辑：验证输入和业务约束，并遵守 AgentResponseService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _validate_citations(
        self, *, context: TrustedRunContext, output: CaseQaAgentOutput
    ) -> None:
        citations = {
            citation_id
            for part in output.parts
            for citation_id in (_parse_evidence_ref(value) for value in part.citation_refs)
            if citation_id is not None
        }
        all_references = {value for part in output.parts for value in part.citation_refs}
        if len(citations) != len(all_references):
            raise AgentResponseCitationError("Case Q&A citations must be evidence:<UUID> references")
        if not citations:
            return
        active = set(
            (
                await self._session.scalars(
                    select(EvidenceItem.evidence_id).where(
                        EvidenceItem.tenant_id == context.tenant_id,
                        EvidenceItem.case_id == context.case_id,
                        EvidenceItem.lifecycle_status == "active",
                        EvidenceItem.evidence_id.in_(citations),
                    )
                )
            ).all()
        )
        if active != citations:
            raise AgentResponseCitationError("Case Q&A citation is not active Evidence in this Case")

    # 1. 输入：调用方传入的 self、context、message_id。
    # 2. 逻辑：加载持久化或外部数据，并遵守 AgentResponseService 所属的业务约束。
    # 3. 输出：返回签名约定的 ConversationMessage；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_replayed_message(
        self, *, context: TrustedRunContext, message_id: UUID
    ) -> ConversationMessage:
        message = await self._session.scalar(
            select(ConversationMessage)
            .join(AgentRun, AgentRun.turn_id == ConversationMessage.turn_id)
            .where(
                AgentRun.tenant_id == context.tenant_id,
                AgentRun.case_id == context.case_id,
                AgentRun.conversation_id == context.conversation_id,
                AgentRun.turn_id == context.turn_id,
                AgentRun.run_id == context.run_id,
                ConversationMessage.message_id == message_id,
                ConversationMessage.role == MessageRole.ASSISTANT.value,
                ConversationMessage.message_type == "case_qa_answer",
            )
        )
        if message is None:
            raise AgentResponseScopeError("replayed Q&A response is unavailable in the trusted Run")
        return message


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 UUID | None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _parse_evidence_ref(value: str) -> UUID | None:
    prefix = "evidence:"
    if not value.startswith(prefix):
        return None
    try:
        return UUID(value.removeprefix(prefix))
    except ValueError:
        return None


# 1. 输入：调用方传入的 output。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _render_answer(output: CaseQaAgentOutput) -> str:
    lines = [part.text for part in output.parts]
    for part in output.parts:
        if part.citation_refs:
            lines.append("Sources: " + ", ".join(part.citation_refs))
        if part.uncertainty_code:
            lines.append("Uncertainty: " + part.uncertainty_code)
    if output.gap_codes:
        lines.append("Gaps: " + ", ".join(output.gap_codes))
    if output.suggested_next_actions:
        lines.append("Next actions: " + "; ".join(output.suggested_next_actions))
    return "\n".join(lines)


# 1. 输入：调用方传入的 context。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AuthorizedActor；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _case_qa_actor(context: TrustedRunContext) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid5(NAMESPACE_URL, f"agent:case_qa:{context.tenant_id}"),
        actor_type=ActorType.AGENT,
        user_id=None,
        tenant_id=context.tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id=str(context.operation_id),
    )
