"""JWT identity validation without token-claim authorization."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from jose import JWTError, jwt

from app.config import Settings


class AuthenticationError(ValueError):
    """Raised when a bearer token cannot establish a valid identity."""


@dataclass(frozen=True, slots=True)
class TokenIdentity:
    user_id: UUID
    tenant_id: UUID


def authenticate_bearer_token(token: str, settings: Settings) -> TokenIdentity:
    """Verify required JWT identity claims without logging token material."""
    try:
        claims = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["iss", "aud", "sub", "tenant_id", "iat", "exp", "jti"]},
        )
        return TokenIdentity(
            user_id=UUID(str(claims["sub"])),
            tenant_id=UUID(str(claims["tenant_id"])),
        )
    except (JWTError, KeyError, ValueError, TypeError) as exc:
        raise AuthenticationError("invalid bearer token") from exc
