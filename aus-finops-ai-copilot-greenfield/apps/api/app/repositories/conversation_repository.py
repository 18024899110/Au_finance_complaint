from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import (
    AgentRun,
    Case,
    Conversation,
    ConversationMessage,
    ConversationTurn,
    OutboxEvent,
    TurnStatus,
)


@dataclass(frozen=True, slots=True)
class AcceptedTurn:
    turn: ConversationTurn
    run: AgentRun
    message: ConversationMessage
    outbox_event: OutboxEvent
    was_duplicate: bool


class ConversationRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id。
    # 2. 逻辑：创建新的领域记录，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[Case, Conversation]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def create_case_with_primary_conversation(
        self, *, tenant_id: UUID
    ) -> tuple[Case, Conversation]:
        case = Case(tenant_id=tenant_id)
        self._session.add(case)
        await self._session.flush()
        conversation = Conversation(tenant_id=tenant_id, case_id=case.case_id)
        self._session.add(conversation)
        await self._session.flush()
        return case, conversation

    # 1. 输入：调用方传入的 self、case_id、tenant_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Case | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_case_for_tenant(self, *, case_id: UUID, tenant_id: UUID) -> Case | None:
        return (
            await self._session.execute(
                select(Case).where(Case.case_id == case_id, Case.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()

    # 1. 输入：调用方传入的 self、conversation_id、tenant_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Conversation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_conversation_for_tenant(
        self, *, conversation_id: UUID, tenant_id: UUID
    ) -> Conversation | None:
        return (
            await self._session.execute(
                select(Conversation).where(
                    Conversation.conversation_id == conversation_id,
                    Conversation.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()

    # 1. 输入：调用方传入的 self、case_id、tenant_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Conversation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_conversation_for_case_tenant(
        self, *, case_id: UUID, tenant_id: UUID
    ) -> Conversation | None:
        return (
            await self._session.execute(
                select(Conversation).where(
                    Conversation.case_id == case_id,
                    Conversation.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()

    # 1. 输入：调用方传入的 self、conversation_id、tenant_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Conversation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_conversation_for_tenant(
        self, *, conversation_id: UUID, tenant_id: UUID
    ) -> Conversation | None:
        return (
            await self._session.execute(
                select(Conversation)
                .where(
                    Conversation.conversation_id == conversation_id,
                    Conversation.tenant_id == tenant_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

    # 1. 输入：调用方传入的 self、conversation_id、idempotency_key。
    # 2. 逻辑：按条件查询目标记录，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ConversationTurn | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def find_turn_by_idempotency_key(
        self, *, conversation_id: UUID, idempotency_key: str
    ) -> ConversationTurn | None:
        return (
            await self._session.execute(
                select(ConversationTurn).where(
                    ConversationTurn.conversation_id == conversation_id,
                    ConversationTurn.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()

    # 1. 输入：调用方传入的 self、conversation_id。
    # 2. 逻辑：按条件查询目标记录，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ConversationTurn | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def find_active_turn(self, *, conversation_id: UUID) -> ConversationTurn | None:
        return (
            await self._session.execute(
                select(ConversationTurn).where(
                    ConversationTurn.conversation_id == conversation_id,
                    ConversationTurn.status.in_(
                        (TurnStatus.ACCEPTED, TurnStatus.RUNNING, TurnStatus.CANCELLING)
                    ),
                )
            )
        ).scalar_one_or_none()

    # 1. 输入：调用方传入的 self、turn_id、tenant_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentRun | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_run_for_turn(self, *, turn_id: UUID, tenant_id: UUID) -> AgentRun | None:
        return (
            await self._session.execute(
                select(AgentRun)
                .where(AgentRun.turn_id == turn_id, AgentRun.tenant_id == tenant_id)
                .order_by(AgentRun.attempt_no.desc())
            )
        ).scalars().first()

    # 1. 输入：调用方传入的 self、turn。
    # 2. 逻辑：加载持久化或外部数据，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AcceptedTurn；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def load_accepted_turn(self, *, turn: ConversationTurn) -> AcceptedTurn:
        message = await self._session.get(ConversationMessage, turn.user_message_id)
        run = (
            await self._session.execute(
                select(AgentRun)
                .where(AgentRun.turn_id == turn.turn_id)
                .order_by(AgentRun.attempt_no)
            )
        ).scalar_one()
        event = (
            await self._session.execute(
                select(OutboxEvent).where(
                    OutboxEvent.reference_type == "agent_run",
                    OutboxEvent.reference_id == run.run_id,
                )
            )
        ).scalar_one()
        if message is None:
            raise RuntimeError("Turn user message is missing")
        return AcceptedTurn(turn, run, message, event, was_duplicate=True)

    # 1. 输入：调用方传入的 self、conversation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def next_message_sequence(self, *, conversation_id: UUID) -> int:
        result = await self._session.scalar(
            select(func.coalesce(func.max(ConversationMessage.sequence_no), 0)).where(
                ConversationMessage.conversation_id == conversation_id
            )
        )
        return int(result or 0) + 1
