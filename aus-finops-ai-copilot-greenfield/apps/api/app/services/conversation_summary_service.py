"""Create encrypted, provenance-checked Conversation summaries."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import ConversationSummary
from apps.api.app.models.conversation import AgentRun, AgentRunStatus, ConversationTurn, TurnStatus
from apps.api.app.repositories.agent_harness_repository import (
    AgentHarnessRepository,
    HarnessConflictError,
)
from apps.api.app.repositories.conversation_summary_repository import (
    ConversationMessageMetadata,
    ConversationSummaryRepository,
)
from packages.agent_harness.conversation_compaction import (
    ConversationSummaryProposal,
    ProtectedSummaryPayload,
    SummaryPayloadProtector,
    canonical_structured_summary,
)
from packages.schemas.agent_types import TrustedRunContext


@dataclass(frozen=True, slots=True)
class PersistedConversationSummary:
    summary_id: UUID
    summary_version: int
    first_sequence_no: int
    last_sequence_no: int
    summary_hash: str
    structured_payload: ProtectedSummaryPayload
    natural_payload: ProtectedSummaryPayload


class ConversationSummaryService:
    """Summary writes participate in the caller's transaction and never create fallback text."""

    # 1. 输入：调用方传入的 self、session、protector。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession, *, protector: SummaryPayloadProtector) -> None:
        self._session = session
        self._protector = protector
        self._harness_repository = AgentHarnessRepository(session)
        self._repository = ConversationSummaryRepository(session)

    # 1. 输入：调用方传入的 self、context、proposal。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryService 所属的业务约束。
    # 3. 输出：返回签名约定的 PersistedConversationSummary；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def persist(
        self,
        *,
        context: TrustedRunContext,
        proposal: ConversationSummaryProposal,
    ) -> PersistedConversationSummary:
        run = await self._harness_repository.lock_run(
            tenant_id=context.tenant_id, case_id=context.case_id, run_id=context.run_id
        )
        self._require_completed_run(run=run, context=context)
        turn = await self._session.get(ConversationTurn, context.turn_id, with_for_update=True)
        if turn is None or turn.status != TurnStatus.COMPLETED or turn.terminal_run_id != context.run_id:
            raise HarnessConflictError("conversation summaries require a completed Turn")
        conversation = await self._repository.ensure_scope(
            tenant_id=context.tenant_id, conversation_id=context.conversation_id, lock=True
        )
        summary_hash = _summary_hash(proposal)
        existing = await self._repository.summary_for_run(
            tenant_id=context.tenant_id, run_id=context.run_id
        )
        if existing is not None:
            if existing.summary_hash != summary_hash:
                raise HarnessConflictError("completed Run already has a different conversation summary")
            return _persisted(existing)
        if conversation.summary_cursor != proposal.expected_summary_cursor:
            raise HarnessConflictError("conversation summary cursor does not match")
        if proposal.first_sequence_no != proposal.expected_summary_cursor + 1:
            raise HarnessConflictError("conversation summary range must start after the cursor")
        source_messages = await self._source_messages(
            conversation_id=context.conversation_id,
            proposal=proposal,
        )
        if not await self._repository.range_has_complete_turn_boundaries(
            conversation_id=context.conversation_id, messages=source_messages
        ):
            raise HarnessConflictError("conversation summary range cuts through a Turn")
        source_message_ids = {message.message_id for message in source_messages}
        statement_message_ids = {
            message_id
            for statement in (*proposal.structured.decisions, *proposal.structured.open_questions)
            for message_id in statement.source_message_ids
        }
        if not statement_message_ids.issubset(source_message_ids):
            raise HarnessConflictError("summary statement source is outside the validated message range")
        structured_payload = self._protector.protect(
            tenant_id=context.tenant_id,
            plaintext=canonical_structured_summary(proposal.structured),
        )
        natural_payload = self._protector.protect(
            tenant_id=context.tenant_id, plaintext=proposal.natural_summary
        )
        if structured_payload.key_ref != natural_payload.key_ref:
            raise HarnessConflictError("summary payloads must use one key reference")
        summary = ConversationSummary(
            summary_id=uuid4(),
            tenant_id=context.tenant_id,
            conversation_id=context.conversation_id,
            created_by_run_id=context.run_id,
            summary_version=await self._repository.next_version(
                tenant_id=context.tenant_id, conversation_id=context.conversation_id
            ),
            first_message_id=source_messages[0].message_id,
            last_message_id=source_messages[-1].message_id,
            first_sequence_no=proposal.first_sequence_no,
            last_sequence_no=proposal.last_sequence_no,
            source_message_manifest=[
                {
                    "message_id": str(message.message_id),
                    "sequence_no": message.sequence_no,
                    "content_hash": message.content_hash,
                }
                for message in source_messages
            ],
            structured_payload_ciphertext=structured_payload.ciphertext,
            natural_payload_ciphertext=natural_payload.ciphertext,
            content_key_ref=structured_payload.key_ref,
            summary_schema_version="1",
            model_policy_id=context.runtime_configuration.model_policy_id,
            prompt_bundle_id=context.runtime_configuration.prompt_bundle_id,
            summary_hash=summary_hash,
            supersedes_summary_id=None,
            status="active",
        )
        await self._repository.append(summary)
        advanced = await self._repository.advance_cursor(
            tenant_id=context.tenant_id,
            conversation_id=context.conversation_id,
            expected_summary_cursor=proposal.expected_summary_cursor,
            next_summary_cursor=proposal.last_sequence_no,
        )
        if not advanced:
            raise HarnessConflictError("conversation summary cursor CAS did not match")
        await self._session.flush()
        return _persisted(summary, structured_payload=structured_payload, natural_payload=natural_payload)

    # 1. 输入：调用方传入的 self、conversation_id、proposal。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ConversationMessageMetadata, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _source_messages(
        self,
        *,
        conversation_id: UUID,
        proposal: ConversationSummaryProposal,
    ) -> tuple[ConversationMessageMetadata, ...]:
        messages = await self._repository.message_metadata_in_range(
            conversation_id=conversation_id,
            first_sequence_no=proposal.first_sequence_no,
            last_sequence_no=proposal.last_sequence_no,
        )
        expected_sequences = tuple(range(proposal.first_sequence_no, proposal.last_sequence_no + 1))
        if tuple(message.sequence_no for message in messages) != expected_sequences:
            raise HarnessConflictError("conversation summary source range is incomplete")
        return messages

    # 1. 输入：调用方传入的 run、context。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 ConversationSummaryService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_completed_run(*, run: AgentRun, context: TrustedRunContext) -> None:
        if run.conversation_id != context.conversation_id or run.turn_id != context.turn_id:
            raise HarnessConflictError("conversation summary Run does not match the trusted context")
        if run.status != AgentRunStatus.COMPLETED:
            raise HarnessConflictError("conversation summaries require a completed Run")


# 1. 输入：调用方传入的 proposal。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _summary_hash(proposal: ConversationSummaryProposal) -> str:
    encoded = "\n".join((canonical_structured_summary(proposal.structured), proposal.natural_summary))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


# 1. 输入：调用方传入的 summary、structured_payload、natural_payload。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 PersistedConversationSummary；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _persisted(
    summary: ConversationSummary,
    *,
    structured_payload: ProtectedSummaryPayload | None = None,
    natural_payload: ProtectedSummaryPayload | None = None,
) -> PersistedConversationSummary:
    if summary.created_by_run_id is None:
        raise HarnessConflictError("conversation summary has no creating Run")
    return PersistedConversationSummary(
        summary_id=summary.summary_id,
        summary_version=summary.summary_version,
        first_sequence_no=summary.first_sequence_no,
        last_sequence_no=summary.last_sequence_no,
        summary_hash=summary.summary_hash,
        structured_payload=structured_payload
        or ProtectedSummaryPayload(
            ciphertext=summary.structured_payload_ciphertext,
            key_ref=summary.content_key_ref,
        ),
        natural_payload=natural_payload
        or ProtectedSummaryPayload(
            ciphertext=summary.natural_payload_ciphertext,
            key_ref=summary.content_key_ref,
        ),
    )
