"""Append-only, tenant-scoped conversation-summary metadata access."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from sqlalchemy import and_, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import ConversationSummary
from apps.api.app.models.conversation import (
    Conversation,
    ConversationMessage,
    ConversationTurn,
    TurnStatus,
)


class ConversationSummaryRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、conversation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def next_version(self, *, tenant_id: UUID, conversation_id: UUID) -> int:
        maximum = await self._session.scalar(
            select(func.max(ConversationSummary.summary_version)).where(
                ConversationSummary.tenant_id == tenant_id,
                ConversationSummary.conversation_id == conversation_id,
            )
        )
        return int(maximum or 0) + 1

    # 1. 输入：调用方传入的 self、tenant_id、conversation_id、lock。
    # 2. 逻辑：校验并确保必要条件成立，并遵守 ConversationSummaryRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Conversation；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def ensure_scope(
        self, *, tenant_id: UUID, conversation_id: UUID, lock: bool = False
    ) -> Conversation:
        query = select(Conversation).where(
            Conversation.tenant_id == tenant_id,
            Conversation.conversation_id == conversation_id,
        )
        if lock:
            query = query.with_for_update()
        conversation = await self._session.scalar(
            query
        )
        if conversation is None:
            raise LookupError("Conversation is not available in this tenant")
        return conversation

    # 1. 输入：调用方传入的 self、conversation_id、message_id、sequence_no。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def message_in_scope(
        self, *, conversation_id: UUID, message_id: UUID, sequence_no: int
    ) -> bool:
        return bool(
            await self._session.scalar(
                select(ConversationMessage.message_id).where(
                    ConversationMessage.conversation_id == conversation_id,
                    ConversationMessage.message_id == message_id,
                    ConversationMessage.sequence_no == sequence_no,
                )
            )
        )

    # 1. 输入：调用方传入的 self、conversation_id、first_sequence_no、last_sequence_no。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ConversationMessageMetadata, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def message_metadata_in_range(
        self,
        *,
        conversation_id: UUID,
        first_sequence_no: int,
        last_sequence_no: int,
    ) -> tuple[ConversationMessageMetadata, ...]:
        rows = await self._session.execute(
            select(
                ConversationMessage.message_id,
                ConversationMessage.sequence_no,
                ConversationMessage.content_hash,
                ConversationMessage.turn_id,
            )
            .where(
                ConversationMessage.conversation_id == conversation_id,
                ConversationMessage.sequence_no >= first_sequence_no,
                ConversationMessage.sequence_no <= last_sequence_no,
            )
            .order_by(ConversationMessage.sequence_no)
        )
        return tuple(
            ConversationMessageMetadata(
                message_id=message_id,
                sequence_no=sequence_no,
                content_hash=content_hash,
                turn_id=turn_id,
            )
            for message_id, sequence_no, content_hash, turn_id in rows.tuples()
        )

    # 1. 输入：调用方传入的 self、conversation_id、messages。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def range_has_complete_turn_boundaries(
        self,
        *,
        conversation_id: UUID,
        messages: tuple[ConversationMessageMetadata, ...],
    ) -> bool:
        turn_ids = {message.turn_id for message in messages if message.turn_id is not None}
        if not turn_ids:
            return True
        all_turn_message_ids = set(
            (
                await self._session.scalars(
                    select(ConversationMessage.message_id).where(
                        ConversationMessage.conversation_id == conversation_id,
                        ConversationMessage.turn_id.in_(turn_ids),
                    )
                )
            ).all()
        )
        range_message_ids = {message.message_id for message in messages}
        if not all_turn_message_ids.issubset(range_message_ids):
            return False
        statuses = set(
            (
                await self._session.scalars(
                    select(ConversationTurn.status).where(ConversationTurn.turn_id.in_(turn_ids))
                )
            ).all()
        )
        return len(statuses) == len(turn_ids) and statuses == {TurnStatus.COMPLETED}

    # 1. 输入：调用方传入的 self、tenant_id、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ConversationSummary | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def summary_for_run(
        self, *, tenant_id: UUID, run_id: UUID
    ) -> ConversationSummary | None:
        return cast(
            ConversationSummary | None,
            await self._session.scalar(
                select(ConversationSummary).where(
                    ConversationSummary.tenant_id == tenant_id,
                    ConversationSummary.created_by_run_id == run_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、conversation_id、expected_summary_cursor、next_summary_cursor。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def advance_cursor(
        self,
        *,
        tenant_id: UUID,
        conversation_id: UUID,
        expected_summary_cursor: int,
        next_summary_cursor: int,
    ) -> bool:
        result = cast(
            CursorResult[Any],
            await self._session.execute(
            update(Conversation)
            .where(
                Conversation.tenant_id == tenant_id,
                Conversation.conversation_id == conversation_id,
                Conversation.summary_cursor == expected_summary_cursor,
            )
            .values(
                summary_cursor=next_summary_cursor,
                version=Conversation.version + 1,
            )
            ),
        )
        return result.rowcount == 1

    # 1. 输入：调用方传入的 self、tenant_id、conversation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ConversationSummary | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def latest_metadata(
        self, *, tenant_id: UUID, conversation_id: UUID
    ) -> ConversationSummary | None:
        return cast(
            ConversationSummary | None,
            await self._session.scalar(
                select(ConversationSummary)
                .where(
                    ConversationSummary.tenant_id == tenant_id,
                    ConversationSummary.conversation_id == conversation_id,
                )
                .order_by(ConversationSummary.summary_version.desc())
                .limit(1)
            ),
        )

    # 1. 输入：调用方传入的 self、summary。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationSummaryRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def append(self, summary: ConversationSummary) -> None:
        """Append an encrypted summary after validating only metadata and source boundaries."""
        await self.ensure_scope(
            tenant_id=summary.tenant_id, conversation_id=summary.conversation_id, lock=True
        )
        expected_version = await self.next_version(
            tenant_id=summary.tenant_id, conversation_id=summary.conversation_id
        )
        if summary.summary_version != expected_version:
            raise ValueError("conversation summary version must be monotonic")
        if summary.status != "active":
            raise ValueError("new conversation summaries must be active")
        if summary.first_sequence_no > summary.last_sequence_no or not await self.message_in_scope(
            conversation_id=summary.conversation_id,
            message_id=summary.first_message_id,
            sequence_no=summary.first_sequence_no,
        ) or not await self.message_in_scope(
            conversation_id=summary.conversation_id,
            message_id=summary.last_message_id,
            sequence_no=summary.last_sequence_no,
        ):
            raise ValueError("conversation summary source range is invalid")
        collision = await self._session.scalar(
            select(ConversationSummary.summary_id).where(
                ConversationSummary.tenant_id == summary.tenant_id,
                ConversationSummary.conversation_id == summary.conversation_id,
                ConversationSummary.status == "active",
                and_(
                    ConversationSummary.first_sequence_no <= summary.last_sequence_no,
                    ConversationSummary.last_sequence_no >= summary.first_sequence_no,
                ),
            )
        )
        if collision is not None:
            raise ValueError("conversation summary source range overlaps an active summary")
        self._session.add(summary)
        await self._session.flush()


@dataclass(frozen=True, slots=True)
class ConversationMessageMetadata:
    message_id: UUID
    sequence_no: int
    content_hash: str
    turn_id: UUID | None
