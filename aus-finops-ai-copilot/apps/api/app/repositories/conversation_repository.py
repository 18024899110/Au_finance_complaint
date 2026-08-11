"""Tenant-scoped persistence for durable Conversations and encrypted messages."""

from __future__ import annotations

from uuid import UUID

from packages.schemas.runtime_types import EncryptedPayload, MessageRole, MessageType
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation, ConversationMessage


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_for_case(
        self, *, tenant_id: UUID, case_id: UUID, for_update: bool = False
    ) -> Conversation | None:
        statement = select(Conversation).where(
            Conversation.tenant_id == tenant_id, Conversation.case_id == case_id
        )
        if for_update:
            statement = statement.with_for_update()
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def reserve_message_sequence(self, *, tenant_id: UUID, conversation_id: UUID) -> int:
        result = await self.session.execute(
            update(Conversation)
            .where(Conversation.tenant_id == tenant_id, Conversation.conversation_id == conversation_id)
            .values(
                next_message_sequence=Conversation.next_message_sequence + 1,
                version=Conversation.version + 1,
            )
            .returning(Conversation.next_message_sequence - 1)
        )
        sequence_no = result.scalar_one_or_none()
        if sequence_no is None:
            raise LookupError("conversation_not_found")
        return int(sequence_no)

    async def insert_encrypted_message(
        self,
        *,
        tenant_id: UUID,
        conversation_id: UUID,
        turn_id: UUID | None,
        message_id: UUID,
        sequence_no: int,
        role: MessageRole,
        message_type: MessageType,
        encrypted: EncryptedPayload,
        created_by: UUID,
    ) -> ConversationMessage:
        message = ConversationMessage(
            message_id=message_id,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            role=role.value,
            message_type=message_type.value,
            content_ciphertext=encrypted.ciphertext,
            content_nonce=encrypted.nonce,
            content_key_version=encrypted.key_version,
            content_fingerprint=encrypted.content_fingerprint,
            created_by=created_by,
            sequence_no=sequence_no,
        )
        self.session.add(message)
        await self.session.flush()
        return message
