from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

import jwt

from apps.api.app.config import Settings


class AuthenticationError(PermissionError):
    """A bearer token is absent, invalid or not valid for this API."""


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    user_id: UUID
    tenant_id: UUID
    expires_at: datetime


# 1. 输入：调用方传入的 token、settings。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AccessTokenClaims；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def decode_access_token_claims(token: str, settings: Settings) -> AccessTokenClaims:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["iss", "aud", "sub", "tenant_id", "iat", "exp", "jti"]},
        )
        return AccessTokenClaims(
            user_id=UUID(claims["sub"]),
            tenant_id=UUID(claims["tenant_id"]),
            expires_at=datetime.fromtimestamp(float(claims["exp"]), tz=UTC),
        )
    except (jwt.PyJWTError, KeyError, TypeError, ValueError, OverflowError) as error:
        raise AuthenticationError("Invalid access token") from error


# 1. 输入：调用方传入的 token、settings。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[UUID, UUID]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def decode_access_token(token: str, settings: Settings) -> tuple[UUID, UUID]:
    claims = decode_access_token_claims(token, settings)
    return claims.user_id, claims.tenant_id


# 1. 输入：调用方传入的 user_id、tenant_id、settings。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def issue_local_access_token(*, user_id: UUID, tenant_id: UUID, settings: Settings) -> str:
    if not settings.local_token_issuer_enabled or settings.environment.lower() != "development":
        raise AuthenticationError("Local token issuer is disabled")
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": str(user_id),
            "tenant_id": str(tenant_id),
            "iat": now,
            # The legacy bridge follows the same bounded development session policy as
            # the login flow; it is not a separate short-lived credential policy.
            "exp": now.timestamp() + settings.development_session_absolute_seconds,
            "jti": str(uuid4()),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
