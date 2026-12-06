from collections.abc import AsyncIterator
from datetime import date
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.main import app
from apps.api.app.routers.policies import get_policy_review_service, get_tenant_policy_service
from apps.api.app.schemas.policies import TenantPolicyUploadRequest
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from packages.schemas.policy_types import (
    PolicyActivationStatus,
    PolicyApplicability,
    PolicyApprovalStatus,
    PolicyVersionRef,
)


def _actor() -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=uuid4(),
        membership_id=uuid4(),
        roles=frozenset({HumanRole.KNOWLEDGE_MANAGER}),
        direct_permissions=frozenset(),
        correlation_id="policy-upload-route-test",
    )


def _headers() -> dict[str, str]:
    return {
        "Idempotency-Key": str(uuid4()),
        "X-Policy-Title": "Deposit dispute policy",
        "X-Policy-Product-Area": "deposits",
        "X-Policy-Jurisdiction": "AU",
        "X-Policy-Effective-From": "2026-01-01",
        "X-Original-Filename": "do-not-return-this-name.pdf",
        "Content-Type": "application/pdf",
    }


def _policy() -> PolicyVersionRef:
    return PolicyVersionRef(
        policy_id=uuid4(),
        source_id=uuid4(),
        source_version_id=uuid4(),
        approval_status=PolicyApprovalStatus.NOT_SUBMITTED,
        activation_status=PolicyActivationStatus.PROCESSING,
        applicability=PolicyApplicability(
            product_area="deposits",
            jurisdiction="AU",
            effective_from=date(2026, 1, 1),
        ),
        version=1,
    )


class _PolicyService:
    def __init__(self) -> None:
        self.actor: AuthorizedActor | None = None
        self.tenant_id: UUID | None = None
        self.title: str | None = None
        self.filename: str | None = None
        self.streamed_chunks: list[bytes] = []

    async def upload(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        request: TenantPolicyUploadRequest,
        stream: AsyncIterator[bytes],
    ) -> PolicyVersionRef:
        self.actor = actor
        self.tenant_id = tenant_id
        self.title = request.title
        self.filename = request.original_filename
        async for chunk in stream:
            self.streamed_chunks.append(chunk)
        return _policy()


class _DeniedPolicyService:
    async def upload(self, **_: object) -> PolicyVersionRef:
        raise AuthorizationDenied("policy upload permission is required")


class _ReviewService:
    def __init__(self) -> None:
        self.arguments: dict[str, object] | None = None

    async def decide(self, **kwargs: object) -> PolicyVersionRef:
        self.arguments = kwargs
        return _policy()


@pytest.fixture
async def client(session: AsyncSession) -> AsyncIterator[httpx.AsyncClient]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as value:
        yield value
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_policy_upload_streams_to_service_and_returns_only_lifecycle_reference(
    client: httpx.AsyncClient,
) -> None:
    actor = _actor()
    service = _PolicyService()

    async def current_actor() -> AuthorizedActor:
        return actor

    async def policy_service() -> _PolicyService:
        return service

    app.dependency_overrides[get_current_actor] = current_actor
    app.dependency_overrides[get_tenant_policy_service] = policy_service

    response = await client.post(
        "/api/v1/policies",
        headers=_headers(),
        content=b"streamed-policy-pdf",
    )

    assert response.status_code == 202
    assert service.actor == actor
    assert service.tenant_id == actor.tenant_id
    assert service.title == "Deposit dispute policy"
    assert service.filename == "do-not-return-this-name.pdf"
    assert service.streamed_chunks == [b"streamed-policy-pdf"]
    payload = response.json()
    assert payload["policy"]["approval_status"] == "not_submitted"
    assert payload["policy"]["activation_status"] == "processing"
    assert "storage_key" not in payload
    assert "do-not-return-this-name.pdf" not in response.text
    assert "streamed-policy-pdf" not in response.text


@pytest.mark.asyncio
async def test_policy_upload_returns_forbidden_when_service_denies_actor(
    client: httpx.AsyncClient,
) -> None:
    async def current_actor() -> AuthorizedActor:
        return _actor()

    async def policy_service() -> _DeniedPolicyService:
        return _DeniedPolicyService()

    app.dependency_overrides[get_current_actor] = current_actor
    app.dependency_overrides[get_tenant_policy_service] = policy_service

    response = await client.post("/api/v1/policies", headers=_headers(), content=b"content")

    assert response.status_code == 403
    assert response.json() == {"detail": "access_denied"}


@pytest.mark.asyncio
async def test_policy_upload_fails_closed_when_policy_limits_are_unconfigured(
    client: httpx.AsyncClient,
) -> None:
    async def current_actor() -> AuthorizedActor:
        return _actor()

    app.dependency_overrides[get_current_actor] = current_actor

    response = await client.post("/api/v1/policies", headers=_headers(), content=b"content")

    assert response.status_code == 503
    assert response.json() == {"detail": "policy_ingestion_limits_not_configured"}


@pytest.mark.asyncio
async def test_policy_review_route_uses_trusted_actor_and_returns_metadata_only(
    client: httpx.AsyncClient,
) -> None:
    actor = _actor()
    service = _ReviewService()

    async def current_actor() -> AuthorizedActor:
        return actor

    async def review_service() -> _ReviewService:
        return service

    policy_id, source_version_id = uuid4(), uuid4()
    app.dependency_overrides[get_current_actor] = current_actor
    app.dependency_overrides[get_policy_review_service] = review_service

    response = await client.post(
        f"/api/v1/policies/{policy_id}/versions/{source_version_id}/review",
        json={"decision": "approve", "reason": "Reviewed", "expected_version": 3},
    )

    assert response.status_code == 200
    assert service.arguments is not None
    assert service.arguments["actor"] == actor
    assert service.arguments["tenant_id"] == actor.tenant_id
    assert service.arguments["policy_id"] == policy_id
    assert service.arguments["source_version_id"] == source_version_id
    assert "storage_key" not in response.json()
