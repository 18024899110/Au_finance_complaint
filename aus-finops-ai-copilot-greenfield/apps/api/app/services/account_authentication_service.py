from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHash, VerificationError, VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.config import Settings
from apps.api.app.models.security import (
    AuthSession,
    MembershipRoleAssignment,
    MembershipStatus,
    Tenant,
    TenantInvitation,
    TenantMembership,
    User,
    UserCredential,
)


class AccountAuthenticationError(PermissionError):
    """A login, registration or session operation was rejected."""


class InvitationError(ValueError):
    """An invitation is invalid, expired, revoked or exhausted."""


class PasswordHasherService:
    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PasswordHasherService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self) -> None:
        self._hasher = PasswordHasher()

    # 1. 输入：调用方传入的 self、password。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PasswordHasherService 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def hash(self, password: str) -> str:
        return self._hasher.hash(password)

    # 1. 输入：调用方传入的 self、encoded、password。
    # 2. 逻辑：校验数据、权限或完整性，并遵守 PasswordHasherService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def verify(self, encoded: str, password: str) -> bool:
        try:
            return self._hasher.verify(encoded, password)
        except (InvalidHash, VerificationError, VerifyMismatchError):
            return False


@dataclass(frozen=True, slots=True)
class SessionSecret:
    value: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class AuthenticatedSession:
    user_id: UUID
    tenant_id: UUID
    session_id: UUID
    expires_at: datetime


class AccountAuthenticationService:
    # 1. 输入：调用方传入的 self、session、settings。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AccountAuthenticationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._passwords = PasswordHasherService()

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 AccountAuthenticationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _require_enabled(self) -> None:
        if (
            self._settings.environment.lower() != "development"
            or not self._settings.development_account_auth_enabled
        ):
            raise AccountAuthenticationError("development_account_auth_disabled")

    # 1. 输入：调用方传入的 self、value。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AccountAuthenticationService 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _peppered_digest(self, value: str) -> str:
        return hmac.new(
            self._settings.development_auth_pepper.get_secret_value().encode("utf-8"),
            value.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    # 1. 输入：调用方传入的 self、tenant_id、created_by、expires_at、max_uses。
    # 2. 逻辑：创建新的领域记录，并遵守 AccountAuthenticationService 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def create_invitation(
        self,
        *,
        tenant_id: UUID,
        created_by: UUID,
        expires_at: datetime | None = None,
        max_uses: int | None = None,
    ) -> str:
        self._require_enabled()
        tenant = await self._session.get(Tenant, tenant_id)
        if tenant is None or tenant.status != "active":
            raise InvitationError("invitation_unavailable")
        code = secrets.token_urlsafe(24)
        now = datetime.now(UTC)
        invitation = TenantInvitation(
            tenant_id=tenant_id,
            code_fingerprint=self._peppered_digest(code),
            code_verifier=self._passwords.hash(code),
            expires_at=expires_at or now + timedelta(seconds=self._settings.development_invitation_lifetime_seconds),
            max_uses=max_uses or self._settings.development_invitation_max_uses,
            created_by=created_by,
        )
        self._session.add(invitation)
        await self._session.flush()
        return code

    # 1. 输入：调用方传入的 self、email、password、display_name、invitation_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AccountAuthenticationService 所属的业务约束。
    # 3. 输出：返回签名约定的 User；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def register(
        self, *, email: str, password: str, display_name: str, invitation_code: str
    ) -> User:
        self._require_enabled()
        normalized_email = _normalize_email(email)
        _validate_password(password)
        now = datetime.now(UTC)
        fingerprint = self._peppered_digest(invitation_code)
        invitation = await self._session.scalar(
            select(TenantInvitation)
            .where(
                TenantInvitation.code_fingerprint == fingerprint,
                TenantInvitation.status == "active",
            )
            .with_for_update()
        )
        if (
            invitation is None
            or _as_utc(invitation.expires_at) <= now
            or invitation.revoked_at is not None
            or invitation.used_count >= invitation.max_uses
            or not self._passwords.verify(invitation.code_verifier, invitation_code)
        ):
            raise InvitationError("invitation_unavailable")
        existing = await self._session.scalar(
            select(User).where(User.normalized_email == normalized_email).with_for_update()
        )
        if existing is not None:
            raise AccountAuthenticationError("registration_unavailable")
        user = User(normalized_email=normalized_email, display_name=display_name.strip())
        self._session.add(user)
        await self._session.flush()
        membership = TenantMembership(tenant_id=invitation.tenant_id, user_id=user.user_id)
        self._session.add(membership)
        await self._session.flush()
        self._session.add(
            MembershipRoleAssignment(
                membership_id=membership.membership_id,
                role="case_handler",
            )
        )
        self._session.add(UserCredential(user_id=user.user_id, password_hash=self._passwords.hash(password)))
        invitation.used_count += 1
        if invitation.used_count >= invitation.max_uses:
            invitation.status = "consumed"
        await self._session.flush()
        return user

    # 1. 输入：调用方传入的 self、email、password、tenant_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AccountAuthenticationService 所属的业务约束。
    # 3. 输出：返回签名约定的 SessionSecret；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def login(self, *, email: str, password: str, tenant_id: UUID | None = None) -> SessionSecret:
        self._require_enabled()
        normalized_email = _normalize_email(email)
        now = datetime.now(UTC)
        user = await self._session.scalar(select(User).where(User.normalized_email == normalized_email))
        credential = (
            await self._session.scalar(
                select(UserCredential).where(UserCredential.user_id == user.user_id)
            )
            if user is not None
            else None
        )
        if user is None or credential is None or user.status != "active":
            raise AccountAuthenticationError("invalid_credentials")
        if credential.locked_until is not None and _as_utc(credential.locked_until) > now:
            raise AccountAuthenticationError("invalid_credentials")
        if not self._passwords.verify(credential.password_hash, password):
            credential.failed_login_count += 1
            if credential.failed_login_count >= self._settings.development_login_max_failures:
                credential.locked_until = now + timedelta(seconds=self._settings.development_login_lock_seconds)
                credential.failed_login_count = 0
            await self._session.flush()
            raise AccountAuthenticationError("invalid_credentials")
        credential.failed_login_count = 0
        credential.locked_until = None
        membership_query = select(TenantMembership).where(
            TenantMembership.user_id == user.user_id,
            TenantMembership.status == MembershipStatus.ACTIVE,
        )
        if tenant_id is not None:
            membership_query = membership_query.where(TenantMembership.tenant_id == tenant_id)
        membership = await self._session.scalar(membership_query.order_by(TenantMembership.created_at))
        if membership is None:
            raise AccountAuthenticationError("invalid_credentials")
        secret = secrets.token_urlsafe(32)
        expires_at = now + timedelta(seconds=self._settings.development_session_absolute_seconds)
        self._session.add(
            AuthSession(
                user_id=user.user_id,
                tenant_id=membership.tenant_id,
                token_hash=self._peppered_digest(secret),
                expires_at=expires_at,
            )
        )
        await self._session.flush()
        return SessionSecret(secret, expires_at)

    # 1. 输入：调用方传入的 self、secret。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AccountAuthenticationService 所属的业务约束。
    # 3. 输出：返回签名约定的 AuthenticatedSession；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def authenticate_session(self, secret: str) -> AuthenticatedSession:
        self._require_enabled()
        now = datetime.now(UTC)
        auth_session = await self._session.scalar(
            select(AuthSession).where(
                AuthSession.token_hash == self._peppered_digest(secret),
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
        )
        if auth_session is None:
            raise AccountAuthenticationError("authentication_required")
        if _as_utc(auth_session.last_seen_at) + timedelta(seconds=self._settings.development_session_idle_seconds) <= now:
            auth_session.revoked_at = now
            await self._session.flush()
            raise AccountAuthenticationError("authentication_required")
        user = await self._session.get(User, auth_session.user_id)
        membership = await self._session.scalar(
            select(TenantMembership).where(
                TenantMembership.tenant_id == auth_session.tenant_id,
                TenantMembership.user_id == auth_session.user_id,
                TenantMembership.status == MembershipStatus.ACTIVE,
            )
        )
        if user is None or user.status != "active" or membership is None:
            raise AccountAuthenticationError("authentication_required")
        auth_session.last_seen_at = now
        await self._session.flush()
        return AuthenticatedSession(
            auth_session.user_id,
            auth_session.tenant_id,
            auth_session.session_id,
            _as_utc(auth_session.expires_at),
        )

    # 1. 输入：调用方传入的 self、secret。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AccountAuthenticationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def revoke(self, secret: str) -> None:
        self._require_enabled()
        auth_session = await self._session.scalar(
            select(AuthSession).where(AuthSession.token_hash == self._peppered_digest(secret)).with_for_update()
        )
        if auth_session is not None and auth_session.revoked_at is None:
            auth_session.revoked_at = datetime.now(UTC)
            await self._session.flush()


# 1. 输入：调用方传入的 email。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _normalize_email(email: str) -> str:
    normalized = email.strip().casefold()
    if "@" not in normalized or len(normalized) > 320:
        raise AccountAuthenticationError("invalid_credentials")
    return normalized


# 1. 输入：调用方传入的 password。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _validate_password(password: str) -> None:
    if len(password) < 12 or len(password) > 256:
        raise ValueError("password_policy_failed")


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 datetime；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
