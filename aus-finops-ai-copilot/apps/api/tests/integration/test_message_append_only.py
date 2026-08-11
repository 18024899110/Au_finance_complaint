from __future__ import annotations

import asyncio
import base64
from uuid import uuid4

import pytest
from app.models.conversation import ConversationMessage
from app.repositories.conversation_repository import ConversationRepository
from app.security.message_cipher import LocalMessageCipher, message_associated_data
from packages.schemas.runtime_types import EncryptedPayload, MessageRole, MessageType
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.integration.test_audit_immutability import _database_url
from tests.integration.test_audit_immutability import (
    migrated_database as audit_migrated_database,
)
from tests.runtime.test_runtime_repositories import _seed_conversation

pytestmark = [pytest.mark.integration, pytest.mark.postgres]


@pytest.fixture(name="migrated_database")
def _migrated_database_fixture() -> None:
    yield from audit_migrated_database.__wrapped__()


def test_encrypted_message_is_append_only_and_never_persists_plaintext(migrated_database: None) -> None:
    async def scenario() -> None:
        engine = create_async_engine(_database_url())
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                tenant_id, user_id, _, conversation_id = await _seed_conversation(session)
                repository = ConversationRepository(session)
                sequence_no = await repository.reserve_message_sequence(
                    tenant_id=tenant_id, conversation_id=conversation_id
                )
                message_id = uuid4()
                associated_data = message_associated_data(
                    tenant_id=tenant_id,
                    conversation_id=conversation_id,
                    message_id=message_id,
                    sequence_no=sequence_no,
                    message_type=MessageType.USER_REQUEST,
                )
                cipher = LocalMessageCipher(
                    keyring={"v1": base64.b64encode(b"a" * 32).decode("ascii")},
                    active_key_version="v1",
                )
                plaintext = "Synthetic confidential complaint message"
                encrypted = cipher.encrypt(plaintext=plaintext, associated_data=associated_data)
                await repository.insert_encrypted_message(
                    tenant_id=tenant_id,
                    conversation_id=conversation_id,
                    turn_id=None,
                    message_id=message_id,
                    sequence_no=sequence_no,
                    role=MessageRole.USER,
                    message_type=MessageType.USER_REQUEST,
                    encrypted=encrypted,
                    created_by=user_id,
                )
                await session.commit()

            async with AsyncSession(engine, expire_on_commit=False) as session:
                persisted = await session.scalar(
                    select(ConversationMessage).where(ConversationMessage.message_id == message_id)
                )
                assert persisted is not None
                assert plaintext.encode("utf-8") not in persisted.content_ciphertext
                assert persisted.content_nonce == encrypted.nonce
                assert cipher.decrypt(
                    encrypted=EncryptedPayload(
                        ciphertext=persisted.content_ciphertext,
                        nonce=persisted.content_nonce,
                        key_version=persisted.content_key_version,
                        content_fingerprint=persisted.content_fingerprint,
                    ),
                    associated_data=associated_data,
                ) == plaintext

                with pytest.raises(Exception, match="conversation_messages is immutable"):
                    await session.execute(
                        text(
                            "UPDATE conversation_messages SET content_ciphertext = :ciphertext "
                            "WHERE message_id = :message_id"
                        ),
                        {"ciphertext": b"replacement", "message_id": message_id},
                    )
        finally:
            await engine.dispose()

    asyncio.run(scenario())
