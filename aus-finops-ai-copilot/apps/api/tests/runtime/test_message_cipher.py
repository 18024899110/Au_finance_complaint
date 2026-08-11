from __future__ import annotations

import base64
import logging
from uuid import uuid4

import pytest
from app.config import Settings
from app.security.message_cipher import (
    LocalMessageCipher,
    MessageCipherError,
    create_message_cipher,
    message_associated_data,
)


def _cipher() -> LocalMessageCipher:
    return LocalMessageCipher(
        keyring={"v1": base64.b64encode(b"a" * 32).decode("ascii")}, active_key_version="v1"
    )


def test_message_cipher_round_trip_uses_random_nonces_and_stable_fingerprint() -> None:
    cipher = _cipher()
    associated_data = message_associated_data(
        tenant_id=uuid4(),
        conversation_id=uuid4(),
        message_id=uuid4(),
        sequence_no=1,
        message_type="user_request",
    )

    first = cipher.encrypt(plaintext="Sensitive complaint body", associated_data=associated_data)
    second = cipher.encrypt(plaintext="Sensitive complaint body", associated_data=associated_data)

    assert first.nonce != second.nonce
    assert first.content_fingerprint == second.content_fingerprint
    assert b"Sensitive complaint body" not in first.ciphertext
    assert cipher.decrypt(encrypted=first, associated_data=associated_data) == "Sensitive complaint body"


def test_message_cipher_rejects_tampering_and_associated_data_mismatch() -> None:
    cipher = _cipher()
    associated_data = b"tenant|conversation|message|1|user_request"
    encrypted = cipher.encrypt(plaintext="body", associated_data=associated_data)

    with pytest.raises(MessageCipherError, match="ciphertext_authentication_failed"):
        cipher.decrypt(
            encrypted=encrypted.model_copy(update={"ciphertext": encrypted.ciphertext[:-1] + b"x"}),
            associated_data=associated_data,
        )
    with pytest.raises(MessageCipherError, match="ciphertext_authentication_failed"):
        cipher.decrypt(encrypted=encrypted, associated_data=b"wrong-scope")


def test_message_cipher_rejects_invalid_keys_and_unknown_key_versions(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(MessageCipherError, match="invalid_message_cipher_key_length"):
        LocalMessageCipher(keyring={"v1": base64.b64encode(b"short").decode("ascii")}, active_key_version="v1")

    cipher = _cipher()
    encrypted = cipher.encrypt(plaintext="never log this", associated_data=b"scope")
    with caplog.at_level(logging.INFO), pytest.raises(
        MessageCipherError, match="unknown_message_cipher_key_version"
    ):
        cipher.decrypt(
            encrypted=encrypted.model_copy(update={"key_version": "retired"}), associated_data=b"scope"
        )
    assert "never log this" not in caplog.text
    assert "a" * 32 not in caplog.text


def test_message_cipher_configuration_is_local_only_and_requires_an_active_key() -> None:
    settings = Settings(
        secret_key="test-secret",
        database_url="postgresql+asyncpg://copilot:copilot@localhost:5432/copilot",
        redis_url="redis://localhost:6379/0",
        message_cipher_provider="local",
        message_cipher_local_keyring={"v1": base64.b64encode(b"a" * 32).decode("ascii")},
        message_cipher_active_key_version="v1",
    )
    assert isinstance(create_message_cipher(settings), LocalMessageCipher)

    with pytest.raises(ValueError, match="local message cipher is only permitted"):
        Settings(
            secret_key="test-secret",
            database_url="postgresql+asyncpg://copilot:copilot@localhost:5432/copilot",
            redis_url="redis://localhost:6379/0",
            environment="staging",
            message_cipher_provider="local",
        )

    with pytest.raises(ValueError, match="requires an active key version"):
        Settings(
            secret_key="test-secret",
            database_url="postgresql+asyncpg://copilot:copilot@localhost:5432/copilot",
            redis_url="redis://localhost:6379/0",
            message_cipher_provider="local",
        )
