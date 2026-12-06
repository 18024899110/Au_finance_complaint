"""Export routes do not reveal Draft existence outside the tenant scope."""

from __future__ import annotations

from uuid import uuid4

import pytest

from apps.api.app.dependencies import get_current_actor
from apps.api.app.main import app
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole


@pytest.mark.asyncio
async def test_export_request_returns_not_found_for_unknown_or_foreign_draft(client) -> None:
    async def current_actor() -> AuthorizedActor:
        return AuthorizedActor(
            actor_id=uuid4(),
            actor_type=ActorType.HUMAN,
            user_id=uuid4(),
            tenant_id=uuid4(),
            membership_id=uuid4(),
            roles=frozenset({HumanRole.CASE_HANDLER}),
            direct_permissions=frozenset(),
            correlation_id="export-route-scope-test",
        )

    app.dependency_overrides[get_current_actor] = current_actor
    try:
        response = await client.post(
            f"/api/v1/drafts/{uuid4()}/exports",
            json={"format": "docx", "client_request_id": str(uuid4())},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json() == {"detail": "not_found"}
