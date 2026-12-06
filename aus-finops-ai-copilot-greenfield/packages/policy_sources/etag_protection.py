"""Worker-only encryption for HTTP conditional-request ETags."""

from __future__ import annotations

import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken

from packages.policy_sources.contracts import ProtectedConditionalEtag


class EtagProtectionError(ValueError):
    """A protected ETag cannot be used safely."""


class FernetConditionalEtagProtector:
    """Encrypt ETags at rest and retain a one-way diagnostic fingerprint."""

    # 1. 输入：调用方传入的 self、key、key_ref。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 FernetConditionalEtagProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def __init__(self, *, key: str, key_ref: str) -> None:
        if not key_ref.strip():
            raise ValueError("ETag protection key_ref is required")
        try:
            decoded_key = base64.urlsafe_b64decode(key.encode("ascii"))
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, TypeError) as error:
            raise ValueError("ETag protection key must be a Fernet key") from error
        self._fingerprint_key = hashlib.sha256(
            b"aus-finops-official-etag-fingerprint-v1\x00" + decoded_key
        ).digest()
        self._key_ref = key_ref

    # 1. 输入：调用方传入的 self、etag。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 FernetConditionalEtagProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 ProtectedConditionalEtag；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def seal(self, *, etag: str) -> ProtectedConditionalEtag:
        if not etag:
            raise EtagProtectionError("ETag must not be empty")
        return ProtectedConditionalEtag(
            ciphertext=self._fernet.encrypt(etag.encode("utf-8")).decode("ascii"),
            key_ref=self._key_ref,
            fingerprint=self._fingerprint(etag),
        )

    # 1. 输入：调用方传入的 self、protected。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 FernetConditionalEtagProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def open(self, *, protected: ProtectedConditionalEtag) -> str:
        if protected.key_ref != self._key_ref:
            raise EtagProtectionError("ETag key reference is unavailable to this Worker")
        try:
            etag = self._fernet.decrypt(protected.ciphertext.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError) as error:
            raise EtagProtectionError("ETag ciphertext cannot be decrypted") from error
        if not etag or not hmac.compare_digest(self._fingerprint(etag), protected.fingerprint):
            raise EtagProtectionError("ETag integrity verification failed")
        return etag

    # 1. 输入：调用方传入的 self、etag。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 FernetConditionalEtagProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def _fingerprint(self, etag: str) -> str:
        return hmac.new(self._fingerprint_key, etag.encode("utf-8"), hashlib.sha256).hexdigest()
