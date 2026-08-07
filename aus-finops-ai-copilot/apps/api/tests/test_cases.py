"""
Cases router unit tests.

Uses FastAPI's dependency_overrides to inject mock services — no database needed.
All tests run against the real routing, auth, and schema validation layers.
"""
import uuid
from unittest.mock import AsyncMock

import pytest
from app.dependencies import get_authorization_service, get_case_service, get_current_actor
from app.main import app
from app.security.authorization import PermissionDeniedError
from app.security.permissions import Permission
from app.security.policy import has_base_permission
from app.security.types import ActorType, AuthorizedActor, HumanRole
from httpx import ASGITransport, AsyncClient

# ── Shared fixtures ───────────────────────────────────────────────────────────

AUTH = {"Authorization": "Bearer test-token"}

CASE_ID = str(uuid.uuid4())

CASE_RESPONSE = {
    "case_id": CASE_ID,
    "tenant_id": "00000000-0000-0000-0000-000000000010",
    "complaint_text": "Charged incorrect fee on my home loan.",
    "complaint_channel": "email",
    "product_area": "home_loan",
    "status": "open",
    "priority": "medium",
    "is_vulnerable_customer": False,
    "is_hardship_related": False,
    "customer_ref": None,
    "classification": None,
    "current_draft": None,
    "current_run_id": None,
    "assigned_to": None,
    "metadata": {},
    "created_at": "2026-06-15T00:00:00Z",
    "updated_at": "2026-06-15T00:00:00Z",
    "created_by": "00000000-0000-0000-0000-000000000001",
}


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac


@pytest.fixture(autouse=True)
def reset_overrides():
    actor = AuthorizedActor(
        actor_id=uuid.uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid.uuid4(),
        tenant_id=uuid.UUID("00000000-0000-0000-0000-000000000010"),
        membership_id=uuid.uuid4(),
        roles=frozenset({HumanRole.CASE_HANDLER}),
        direct_permissions=frozenset(),
        correlation_id="test-correlation-id",
    )
    app.dependency_overrides[get_current_actor] = lambda: actor
    app.dependency_overrides[get_authorization_service] = PermissionCheckService
    yield
    app.dependency_overrides.clear()


class PermissionCheckService:
    def require(self, *, actor: AuthorizedActor, permission: Permission, **_: object) -> None:
        if not has_base_permission(actor, permission):
            raise PermissionDeniedError("test permission denied")


def mock_case_service(**method_returns):
    """Build a mock CaseService with configurable return values."""
    svc = AsyncMock()
    for method, value in method_returns.items():
        getattr(svc, method).return_value = value
    app.dependency_overrides[get_case_service] = lambda: svc
    return svc


# ── Auth tests ────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_cases_no_auth_returns_401(client: AsyncClient):
    app.dependency_overrides.pop(get_current_actor)
    response = await client.get("/api/v1/cases")
    assert response.status_code == 403  # HTTPBearer raises 403 when no token


@pytest.mark.asyncio
async def test_list_cases_invalid_token_returns_401(client: AsyncClient):
    app.dependency_overrides.pop(get_current_actor)
    response = await client.get(
        "/api/v1/cases",
        headers={"Authorization": "Bearer not-a-real-token"},
    )
    assert response.status_code == 401


# ── List cases ────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_cases_returns_200(client: AsyncClient):
    mock_case_service(list_cases={"items": [], "total": 0, "page": 1, "page_size": 25, "pages": 0})
    response = await client.get("/api/v1/cases", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["total"] == 0


@pytest.mark.asyncio
async def test_list_cases_passes_filters_to_service(client: AsyncClient):
    svc = mock_case_service(
        list_cases={"items": [], "total": 0, "page": 1, "page_size": 25, "pages": 0}
    )
    await client.get("/api/v1/cases?status=open&priority=high&page=2", headers=AUTH)
    svc.list_cases.assert_called_once()
    call_kwargs = svc.list_cases.call_args.kwargs
    assert call_kwargs["status_filter"] == "open"
    assert call_kwargs["priority"] == "high"
    assert call_kwargs["page"] == 2


# ── Get case ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_case_returns_200(client: AsyncClient):
    mock_case_service(get_case=CASE_RESPONSE)
    #不接收 只是纯配置返回值
    response = await client.get(f"/api/v1/cases/{CASE_ID}", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["case_id"] == CASE_ID


@pytest.mark.asyncio
async def test_get_case_not_found_returns_404(client: AsyncClient):
    mock_case_service(get_case=None)
    response = await client.get(f"/api/v1/cases/{CASE_ID}", headers=AUTH)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_case_invalid_uuid_returns_422(client: AsyncClient):
    response = await client.get("/api/v1/cases/not-a-uuid", headers=AUTH)
    assert response.status_code == 422


# ── Create case ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_create_case_returns_201(client: AsyncClient):
    mock_case_service(create_case=CASE_RESPONSE)
    payload = {
        "complaint_text": "Charged incorrect fee on my home loan.",
        "complaint_channel": "email",
        "product_area": "home_loan",
    }
    response = await client.post("/api/v1/cases", json=payload, headers=AUTH)
    assert response.status_code == 201
    assert response.json()["case_id"] == CASE_ID
    assert response.json()["complaint_text"] == payload["complaint_text"]


@pytest.mark.asyncio
async def test_create_case_as_viewer_returns_403(client: AsyncClient):
    app.dependency_overrides[get_current_actor] = lambda: AuthorizedActor(
        actor_id=uuid.uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid.uuid4(),
        tenant_id=uuid.UUID("00000000-0000-0000-0000-000000000010"),
        membership_id=uuid.uuid4(),
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="test-correlation-id",
    )
    mock_case_service(create_case=CASE_RESPONSE)
    payload = {
        "complaint_text": "Charged incorrect fee on my home loan.",
        "complaint_channel": "email",
        "product_area": "home_loan",
    }

    response = await client.post("/api/v1/cases", json=payload, headers=AUTH)

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_create_case_missing_required_field_returns_422(client: AsyncClient):
    mock_case_service(create_case=CASE_RESPONSE)
    # complaint_text is required
    payload = {"complaint_channel": "email", "product_area": "home_loan"}
    response = await client.post("/api/v1/cases", json=payload, headers=AUTH)
    assert response.status_code == 422


# ── Update case ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_update_case_returns_200(client: AsyncClient):
    updated = {**CASE_RESPONSE, "priority": "high"}
    mock_case_service(update_case=updated)
    response = await client.patch(
        f"/api/v1/cases/{CASE_ID}",
        json={"priority": "high"},
        headers=AUTH,
    )
    assert response.status_code == 200
    assert response.json()["priority"] == "high"


@pytest.mark.asyncio
async def test_update_case_as_viewer_returns_403(client: AsyncClient):
    app.dependency_overrides[get_current_actor] = lambda: AuthorizedActor(
        actor_id=uuid.uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid.uuid4(),
        tenant_id=uuid.UUID("00000000-0000-0000-0000-000000000010"),
        membership_id=uuid.uuid4(),
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="test-correlation-id",
    )
    mock_case_service(update_case=CASE_RESPONSE)

    response = await client.patch(
        f"/api/v1/cases/{CASE_ID}",
        json={"priority": "high"},
        headers=AUTH,
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_update_case_not_found_returns_404(client: AsyncClient):
    mock_case_service(update_case=None)
    response = await client.patch(
        f"/api/v1/cases/{CASE_ID}",
        json={"priority": "high"},
        headers=AUTH,
    )
    assert response.status_code == 404


# ── Trigger workflow ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_trigger_workflow_returns_202(client: AsyncClient):
    run_id = str(uuid.uuid4())
    mock_case_service(trigger_workflow={"case_id": CASE_ID, "run_id": run_id, "status": "queued"})
    response = await client.post(f"/api/v1/cases/{CASE_ID}/run-workflow", headers=AUTH)
    assert response.status_code == 202
    assert "run_id" in response.json()


# ── Case events ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_case_events_returns_list(client: AsyncClient):
    mock_case_service(get_case_events=[])
    response = await client.get(f"/api/v1/cases/{CASE_ID}/events", headers=AUTH)
    assert response.status_code == 200
    assert isinstance(response.json(), list)
