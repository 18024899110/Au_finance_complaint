"""Health endpoint tests."""
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.dependencies import get_case_service
from app.main import app


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac


@pytest.fixture(autouse=True)
def reset_overrides():
    yield
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_health_returns_200(client: AsyncClient):
    response = await client.get("/health")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_health_body(client: AsyncClient):
    response = await client.get("/health")
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "AUS FinOps AI Copilot API"
    assert "version" in data
    assert "timestamp" in data


@pytest.mark.asyncio
async def test_unauthenticated_case_list_returns_403(client: AsyncClient):
    response = await client.get("/api/v1/cases")
    assert response.status_code in (401, 403, 422)


@pytest.mark.asyncio
async def test_dev_token_authentication_does_not_require_database(client: AsyncClient):
    svc = AsyncMock()
    svc.list_cases.return_value = {
        "items": [],
        "total": 0,
        "page": 1,
        "page_size": 25,
        "pages": 0,
    }
    app.dependency_overrides[get_case_service] = lambda: svc

    response = await client.get(
        "/api/v1/cases",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_dev_token_is_rejected_in_production_without_demo_auth(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DEMO_AUTH_ENABLED", "false")
    get_settings.cache_clear()

    response = await client.get(
        "/api/v1/cases",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_demo_auth_allows_seeded_admin_in_production_when_explicitly_enabled(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DEMO_AUTH_ENABLED", "true")
    monkeypatch.setenv("DEMO_AUTH_TOKEN", "dev-token")
    get_settings.cache_clear()

    svc = AsyncMock()
    svc.list_cases.return_value = {
        "items": [],
        "total": 0,
        "page": 1,
        "page_size": 25,
        "pages": 0,
    }
    app.dependency_overrides[get_case_service] = lambda: svc

    response = await client.get(
        "/api/v1/cases",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
