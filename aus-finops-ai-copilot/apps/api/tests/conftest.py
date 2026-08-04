"""Shared API test fixtures with fail-closed infrastructure defaults."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from app.security.types import ActorType, AuthorizedActor, HumanRole
from httpx import ASGITransport, AsyncClient
from jose import jwt
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests._support import require_safe_test_database_url

TEST_JWT_SECRET = "test-only-secret-key-at-least-32-characters"

# Settings are instantiated while application modules are imported during collection.
os.environ.setdefault("SECRET_KEY", TEST_JWT_SECRET)
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/finops_test",
)
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/15")


@pytest.fixture
async def api_client() -> AsyncIterator[AsyncClient]:
    from app.config import get_settings
    from app.main import app

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield client

    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.fixture
def jwt_for() -> Callable[[UUID, UUID, datetime], str]:
    """Issue an ordinary test JWT containing identity and tenant claims only."""

    def issue(user_id: UUID, tenant_id: UUID, expires_at: datetime) -> str:
        issued_at = datetime.now(UTC)
        return jwt.encode(
            {
                "iss": "aus-finops-test",
                "aud": "aus-finops-api",
                "sub": str(user_id),
                "tenant_id": str(tenant_id),
                "iat": int(issued_at.timestamp()),
                "exp": int(expires_at.timestamp()),
                "jti": str(uuid4()),
            },
            TEST_JWT_SECRET,
            algorithm="HS256",
        )

    return issue


@pytest.fixture
def make_actor() -> Callable[..., AuthorizedActor]:
    """Build an immutable actor without putting business content in test identity state."""

    def build(
        *,
        actor_type: ActorType = ActorType.HUMAN,
        roles: frozenset[HumanRole] = frozenset(),
        direct_permissions: frozenset[str] = frozenset(),
    ) -> AuthorizedActor:
        is_human = actor_type is ActorType.HUMAN
        return AuthorizedActor(
            actor_id=uuid4(),
            actor_type=actor_type,
            user_id=uuid4() if is_human else None,
            tenant_id=uuid4(),
            membership_id=uuid4() if is_human else None,
            roles=roles,
            direct_permissions=direct_permissions,
            correlation_id="test-correlation-id",
        )

    return build


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    raw_url = os.getenv("TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_async_engine(require_safe_test_database_url(raw_url))
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(bind=connection, expire_on_commit=False)
        try:
            yield session
        finally:
            await session.close()
            if transaction.is_active:
                await transaction.rollback()
    await engine.dispose()
