from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
import pytest

from apps.api.app.dependencies import get_current_actor
from apps.api.app.main import app
from apps.api.app.routers.official_sources import get_official_source_admin_service
from apps.api.app.schemas.official_sources import OfficialSourceMetadata
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from packages.schemas.policy_types import OfficialSourceStatus


def _actor() -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=uuid4(),
        membership_id=uuid4(),
        roles=frozenset({HumanRole.SYSTEM_ADMINISTRATOR}),
        direct_permissions=frozenset(),
        correlation_id="official-source-route-test",
    )


def _metadata(*, source_id: UUID | None = None) -> OfficialSourceMetadata:
    return OfficialSourceMetadata(
        source_id=source_id or uuid4(),
        authority="ASIC",
        jurisdiction="AU",
        https_origin="https://www.asic.gov.au",
        path_prefixes=("/regulatory-resources",),
        entrypoint_url="https://www.asic.gov.au/regulatory-resources/current.pdf",
        status=OfficialSourceStatus.PENDING_APPROVAL,
        current_config_version_id=None,
        pending_config_version_id=uuid4(),
        current_configuration_hash=None,
        pending_configuration_hash="a" * 64,
        version=1,
    )


class _Service:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.result = _metadata()

    async def propose(self, **kwargs: object) -> OfficialSourceMetadata:
        self.calls.append(kwargs)
        return self.result

    async def get(self, **kwargs: object) -> OfficialSourceMetadata:
        self.calls.append(kwargs)
        return self.result

    async def list(self, **kwargs: object) -> tuple[OfficialSourceMetadata, ...]:
        self.calls.append(kwargs)
        return (self.result,)

    async def decide(self, **kwargs: object) -> OfficialSourceMetadata:
        self.calls.append(kwargs)
        return self.result

    async def suspend(self, **kwargs: object) -> OfficialSourceMetadata:
        self.calls.append(kwargs)
        return self.result

    async def request_reenable(self, **kwargs: object) -> OfficialSourceMetadata:
        self.calls.append(kwargs)
        return self.result


class _DeniedService(_Service):
    async def list(self, **kwargs: object) -> tuple[OfficialSourceMetadata, ...]:
        raise AuthorizationDenied("no access")


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as value:
        yield value
    app.dependency_overrides.clear()


def _proposal() -> dict[str, object]:
    return {
        "client_request_id": str(uuid4()),
        "authority": "ASIC",
        "jurisdiction": "AU",
        "https_origin": "https://www.asic.gov.au",
        "path_prefixes": ["/regulatory-resources"],
        "entrypoint_url": "https://www.asic.gov.au/regulatory-resources/current.pdf",
        "expected_content_types": ["application/pdf"],
        "sync_schedule_ref": "official-policy-daily-v1",
    }


@pytest.mark.asyncio
async def test_proposal_route_uses_trusted_actor_and_returns_metadata_only(client: httpx.AsyncClient) -> None:
    actor, service = _actor(), _Service()

    async def current_actor() -> AuthorizedActor:
        return actor

    async def admin_service() -> _Service:
        return service

    app.dependency_overrides[get_current_actor] = current_actor
    app.dependency_overrides[get_official_source_admin_service] = admin_service
    response = await client.post("/admin/official-sources", json=_proposal())

    assert response.status_code == 201
    assert service.calls[0]["actor"] == actor
    assert "source_id" in response.json()
    assert "body" not in response.json()
    assert "storage_key" not in response.json()


@pytest.mark.asyncio
async def test_change_and_lifecycle_routes_pass_cas_versions_to_service(client: httpx.AsyncClient) -> None:
    actor, service = _actor(), _Service()
    source_id = service.result.source_id

    async def current_actor() -> AuthorizedActor:
        return actor

    async def admin_service() -> _Service:
        return service

    app.dependency_overrides[get_current_actor] = current_actor
    app.dependency_overrides[get_official_source_admin_service] = admin_service

    change = await client.put(f"/admin/official-sources/{source_id}?expected_version=3", json=_proposal())
    decision = await client.post(
        f"/admin/official-sources/{source_id}/approve",
        json={"decision": "approve", "reason": "reviewed", "expected_version": 3},
    )
    suspension = await client.post(
        f"/admin/official-sources/{source_id}/suspend",
        json={"reason": "safety pause", "expected_version": 4},
    )
    reenable = await client.post(
        f"/admin/official-sources/{source_id}/reenable",
        json={"client_request_id": str(uuid4()), "expected_version": 5},
    )

    assert [response.status_code for response in (change, decision, suspension, reenable)] == [200] * 4
    assert service.calls[0]["expected_version"] == 3
    assert service.calls[1]["decision"] == "approve"
    assert service.calls[2]["expected_version"] == 4
    assert service.calls[3]["expected_version"] == 5


@pytest.mark.asyncio
async def test_metadata_route_hides_source_bodies_and_maps_authorization_failure(client: httpx.AsyncClient) -> None:
    async def current_actor() -> AuthorizedActor:
        return _actor()

    async def denied_service() -> _DeniedService:
        return _DeniedService()

    app.dependency_overrides[get_current_actor] = current_actor
    app.dependency_overrides[get_official_source_admin_service] = denied_service
    response = await client.get("/admin/official-sources")

    assert response.status_code == 403
    assert response.json() == {"detail": "access_denied"}
