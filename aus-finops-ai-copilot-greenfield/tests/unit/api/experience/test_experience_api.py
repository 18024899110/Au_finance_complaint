from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
import pytest

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.main import app
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole


def _administrator(tenant_id: UUID) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({HumanRole.SYSTEM_ADMINISTRATOR}),
        direct_permissions=frozenset(),
        correlation_id="experience-api-test",
    )


def _config(tenant_id: UUID) -> dict[str, object]:
    identifiers = {name: str(uuid4()) for name in (
        "privacy_detector_policy_id",
        "generalization_policy_id",
        "reidentification_policy_id",
        "generation_config_id",
        "cooling_off_policy_id",
        "rescan_policy_id",
        "retention_policy_id",
        "retrieval_policy_id",
        "quota_policy_id",
    )}
    return {
        "tenant_id": str(tenant_id),
        "config_version_id": str(uuid4()),
        "enabled": True,
        "kill_switch_active": False,
        **identifiers,
    }


class _MetadataService:
    async def propose(self, **kwargs: object) -> UUID:
        self.calls = kwargs
        return uuid4()


@pytest.fixture
async def client(session) -> AsyncIterator[httpx.AsyncClient]:
    async def override_session():
        yield session

    transport = httpx.ASGITransport(app=app)
    app.dependency_overrides[get_session] = override_session
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as value:
        yield value
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_legacy_historical_case_upload_is_permanently_gone(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/historical-cases", content=b"not accepted")

    assert response.status_code == 410
    assert response.json() == {
        "code": "legacy_historical_case_retired",
        "migration_state": "legacy_reference/quarantined",
    }


@pytest.mark.asyncio
async def test_feature_enable_route_is_metadata_only_and_injects_the_trusted_actor(
    client: httpx.AsyncClient,
) -> None:
    tenant_id = uuid4()
    actor = _administrator(tenant_id)

    async def current_actor() -> AuthorizedActor:
        return actor

    app.dependency_overrides[get_current_actor] = current_actor
    response = await client.post(
        f"/api/v1/tenants/{tenant_id}/experience-feature/enable",
        json={
            "config": _config(tenant_id),
            "evaluation_report_id": str(uuid4()),
            "evaluation_report_hash": "a" * 64,
            "operation_id": str(uuid4()),
        },
    )

    assert response.status_code == 202
    assert response.json()["config"]["enabled"] is False
    assert response.json()["config"]["kill_switch_active"] is True
    assert "search" not in response.text.lower()


def test_openapi_has_no_generic_experience_search_and_retains_legacy_410() -> None:
    schema = app.openapi()

    assert "/api/v1/historical-cases" in schema["paths"]
    assert "410" in schema["paths"]["/api/v1/historical-cases"]["post"]["responses"]
    assert not any("experience" in path and "search" in path for path in schema["paths"])
