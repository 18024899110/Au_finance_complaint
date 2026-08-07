"""
Workflow router unit tests.

Covers: run status polling, step inspection, run history, role-gated continuation.
"""
import uuid
from unittest.mock import AsyncMock

import pytest
from app.dependencies import get_authorization_service, get_current_actor, get_workflow_service
from app.main import app
from app.security.authorization import PermissionDeniedError
from app.security.permissions import Permission
from app.security.policy import has_base_permission
from app.security.types import ActorType, AuthorizedActor, HumanRole
from httpx import ASGITransport, AsyncClient

# ── Fixtures ──────────────────────────────────────────────────────────────────

AUTH = {"Authorization": "Bearer test-token"}

RUN_ID = str(uuid.uuid4())
CASE_ID = str(uuid.uuid4())

RUN_RESPONSE = {
    "run_id": RUN_ID,
    "case_id": CASE_ID,
    "status": "completed",
    "triggered_by": "00000000-0000-0000-0000-000000000001",
    "started_at": "2026-06-15T00:00:00Z",
    "completed_at": "2026-06-15T00:01:00Z",
    "current_node": None,
    "langsmith_trace_url": None,
    "risk_flags": [],
    "review_required": False,
    "error_message": None,
    "state_snapshot": None,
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
        roles=frozenset({HumanRole.COMPLIANCE_REVIEWER}),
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


def mock_workflow_service(**method_returns):
    svc = AsyncMock()
    for method, value in method_returns.items():
        getattr(svc, method).return_value = value
    app.dependency_overrides[get_workflow_service] = lambda: svc
    return svc


# ── Get run ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_run_returns_200(client: AsyncClient):
    mock_workflow_service(get_run=RUN_RESPONSE)
    response = await client.get(f"/api/v1/workflow/runs/{RUN_ID}", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["run_id"] == RUN_ID


@pytest.mark.asyncio
async def test_get_run_not_found_returns_404(client: AsyncClient):
    mock_workflow_service(get_run=None)
    response = await client.get(f"/api/v1/workflow/runs/{RUN_ID}", headers=AUTH)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_run_invalid_uuid_returns_422(client: AsyncClient):
    response = await client.get("/api/v1/workflow/runs/not-a-uuid", headers=AUTH)
    assert response.status_code == 422


# ── Get run steps ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_run_steps_returns_list(client: AsyncClient):
    mock_workflow_service(get_run_steps=[])
    response = await client.get(f"/api/v1/workflow/runs/{RUN_ID}/steps", headers=AUTH)
    assert response.status_code == 200
    assert isinstance(response.json(), list)


@pytest.mark.asyncio
async def test_get_run_steps_returns_step_data(client: AsyncClient):
    steps = [
        {
            "step_id": str(uuid.uuid4()),
            "run_id": RUN_ID,
            "node_name": "classify_case",
            "status": "completed",
            "input_summary": None,
            "output_summary": None,
            "tool_calls": [],
            "started_at": "2026-06-15T00:00:00Z",
            "completed_at": "2026-06-15T00:00:01Z",
            "duration_ms": 1200,
            "error": None,
        }
    ]
    mock_workflow_service(get_run_steps=steps)
    response = await client.get(f"/api/v1/workflow/runs/{RUN_ID}/steps", headers=AUTH)
    assert response.status_code == 200
    assert response.json()[0]["node_name"] == "classify_case"


# ── List case runs ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_case_runs_returns_list(client: AsyncClient):
    mock_workflow_service(list_runs_for_case=[RUN_RESPONSE])
    response = await client.get(f"/api/v1/workflow/cases/{CASE_ID}/runs", headers=AUTH)
    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["run_id"] == RUN_ID


# ── Continue run ──────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_continue_run_as_admin_returns_200(client: AsyncClient):
    mock_workflow_service(continue_run={**RUN_RESPONSE, "status": "running"})
    response = await client.post(
        f"/api/v1/workflow/runs/{RUN_ID}/continue", headers=AUTH
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_continue_run_as_operator_returns_403(client: AsyncClient):
    """Operators cannot continue a paused workflow — only reviewers/admins can."""
    app.dependency_overrides[get_current_actor] = lambda: AuthorizedActor(
        actor_id=uuid.uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid.uuid4(),
        tenant_id=uuid.UUID("00000000-0000-0000-0000-000000000010"),
        membership_id=uuid.uuid4(),
        roles=frozenset({HumanRole.CASE_HANDLER}),
        direct_permissions=frozenset(),
        correlation_id="test-correlation-id",
    )
    mock_workflow_service(continue_run=RUN_RESPONSE)

    response = await client.post(
        f"/api/v1/workflow/runs/{RUN_ID}/continue", headers=AUTH
    )
    assert response.status_code == 403
