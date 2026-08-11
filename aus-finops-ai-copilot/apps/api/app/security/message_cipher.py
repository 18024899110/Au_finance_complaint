"""Local AES-GCM protection for append-only Conversation message content."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
from collections.abc import Mapping
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from packages.schemas.runtime_types import EncryptedPayload, MessageType

if TYPE_CHECKING:
    from app.config import Settings


_AES_KEY_SIZE = 32
_NONCE_SIZE = 12
_ENCRYPTION_KEY_LABEL = b"aus-finops-message-encryption-v1"
_FINGERPRINT_KEY_LABEL = b"aus-finops-message-fingerprint-v1"


class MessageCipherError(ValueError):
    """Raised without including protected message content or key material."""


class MessageCipher(Protocol):
    def encrypt(self, *, plaintext: str, associated_data: bytes) -> EncryptedPayload: ...

    def decrypt(self, *, encrypted: EncryptedPayload, associated_data: bytes) -> str: ...


class LocalMessageCipher:
    """Development-only AES-256-GCM provider backed by versioned local keys."""

    def __init__(self, *, keyring: Mapping[str, str], active_key_version: str) -> None:
        self._keyring = {
            version: _decode_key(version=version, encoded_key=encoded)
            for version, encoded in keyring.items()
        }
        if active_key_version not in self._keyring:
            raise MessageCipherError("unknown_active_message_cipher_key_version")
        self._active_key_version = active_key_version

    def encrypt(self, *, plaintext: str, associated_data: bytes) -> EncryptedPayload:
        key = self._keyring[self._active_key_version]
        nonce = os.urandom(_NONCE_SIZE)
        ciphertext = AESGCM(_derive_key(key, _ENCRYPTION_KEY_LABEL)).encrypt(
            nonce, plaintext.encode("utf-8"), associated_data
        )
        return EncryptedPayload(
            ciphertext=ciphertext,
            nonce=nonce,
            key_version=self._active_key_version,
            content_fingerprint=_fingerprint(plaintext=plaintext, key=key),
        )

    def decrypt(self, *, encrypted: EncryptedPayload, associated_data: bytes) -> str:
        key = self._keyring.get(encrypted.key_version)
        if key is None:
            raise MessageCipherError("unknown_message_cipher_key_version")
        try:
            plaintext = AESGCM(_derive_key(key, _ENCRYPTION_KEY_LABEL)).decrypt(
                encrypted.nonce, encrypted.ciphertext, associated_data
            )
            return plaintext.decode("utf-8")
        except (InvalidTag, UnicodeDecodeError):
            raise MessageCipherError("ciphertext_authentication_failed") from None


def message_associated_data(
    *,
    tenant_id: UUID,
    conversation_id: UUID,
    message_id: UUID,
    sequence_no: int,
    message_type: MessageType | str,
) -> bytes:
    """Bind ciphertext to its immutable tenant, Conversation, and sequence scope."""
    message_type_value = message_type.value if isinstance(message_type, MessageType) else message_type
    return "|".join(
        (str(tenant_id), str(conversation_id), str(message_id), str(sequence_no), message_type_value)
    ).encode("utf-8")


def create_message_cipher(settings: Settings) -> MessageCipher:
    """Create the configured cipher without permitting a local provider outside development."""
    if settings.message_cipher_provider != "local":
        raise MessageCipherError("message_cipher_provider_not_configured")
    if settings.environment != "local":
        raise MessageCipherError("local_message_cipher_not_permitted")
    if settings.message_cipher_active_key_version is None:
        raise MessageCipherError("missing_active_message_cipher_key_version")
    return LocalMessageCipher(
        keyring=settings.message_cipher_local_keyring,
        active_key_version=settings.message_cipher_active_key_version,
    )


def _decode_key(*, version: str, encoded_key: str) -> bytes:
    if not version:
        raise MessageCipherError("invalid_message_cipher_key_version")
    try:
        key = base64.b64decode(encoded_key, validate=True)
    except (binascii.Error, ValueError):
        raise MessageCipherError("invalid_message_cipher_key_encoding") from None
    if len(key) != _AES_KEY_SIZE:
        raise MessageCipherError("invalid_message_cipher_key_length")
    return key


def _derive_key(root_key: bytes, label: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=_AES_KEY_SIZE, salt=None, info=label).derive(root_key)


def _fingerprint(*, plaintext: str, key: bytes) -> str:
    fingerprint_key = _derive_key(key, _FINGERPRINT_KEY_LABEL)
    return hmac.new(fingerprint_key, plaintext.encode("utf-8"), hashlib.sha256).hexdigest()
