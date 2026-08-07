"""Tests for JWT validation without token-claim authorization."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.config import Settings
from jose import jwt


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "secret_key": "test-only-secret-key-at-least-32-characters",
        "database_url": "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/finops_test",
        "redis_url": "redis://127.0.0.1:6379/15",
        "jwt_issuer": "aus-finops-test",
        "jwt_audience": "aus-finops-api",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def issue_token(settings: Settings, **overrides: object) -> str:
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "sub": str(uuid4()),
        "tenant_id": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        "jti": str(uuid4()),
    }
    claims.update(overrides)
    return jwt.encode(claims, settings.secret_key, algorithm=settings.jwt_algorithm)


def test_valid_token_returns_identity_claims_and_ignores_role_claim() -> None:
    from app.security.authentication import authenticate_bearer_token

    settings = make_settings()
    token = issue_token(settings, role="system_administrator")

    claims = authenticate_bearer_token(token, settings)

    assert claims.user_id
    assert claims.tenant_id
    assert not hasattr(claims, "role")


@pytest.mark.parametrize(
    ("claims", "settings_overrides"),
    [
        ({"exp": int((datetime.now(UTC) - timedelta(minutes=1)).timestamp())}, {}),
        ({"iss": "wrong-issuer"}, {}),
        ({"aud": "wrong-audience"}, {}),
        ({"sub": "not-a-uuid"}, {}),
    ],
)
def test_invalid_identity_tokens_are_rejected(
    claims: dict[str, object], settings_overrides: dict[str, object]
) -> None:
    from app.security.authentication import AuthenticationError, authenticate_bearer_token

    settings = make_settings(**settings_overrides)

    with pytest.raises(AuthenticationError):
        authenticate_bearer_token(issue_token(settings, **claims), settings)


def test_universal_dev_token_is_rejected_without_logging_token(caplog: pytest.LogCaptureFixture) -> None:
    from app.security.authentication import AuthenticationError, authenticate_bearer_token

    with pytest.raises(AuthenticationError):
        authenticate_bearer_token("dev-token", make_settings())

    assert "dev-token" not in caplog.text


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_non_local_environment_rejects_local_token_issuer(environment: str) -> None:
    with pytest.raises(ValueError, match="local token issuing"):
        make_settings(environment=environment, local_token_issuer_enabled=True)
