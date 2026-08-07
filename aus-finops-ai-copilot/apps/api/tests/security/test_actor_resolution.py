"""Tests for database-backed actor resolution on every request."""

from __future__ import annotations

from uuid import uuid4

import pytest
from app.repositories.security_repository import MembershipContext
from app.security.types import HumanRole


class MembershipRepository:
    def __init__(self, contexts: list[MembershipContext | None]) -> None:
        self.contexts = contexts

    async def get_active_membership_context(self, **_: object) -> MembershipContext | None:
        return self.contexts.pop(0)


def membership_context(*, roles: frozenset[HumanRole]) -> MembershipContext:
    return MembershipContext(
        membership_id=uuid4(),
        user_id=uuid4(),
        tenant_id=uuid4(),
        membership_version=1,
        roles=roles,
        direct_permissions=frozenset(),
    )


@pytest.mark.asyncio
async def test_actor_resolution_loads_current_roles_from_database_each_request() -> None:
    from app.security.authorization import AuthorizationService

    first = membership_context(roles=frozenset({HumanRole.CASE_HANDLER}))
    revoked = MembershipContext(
        membership_id=first.membership_id,
        user_id=first.user_id,
        tenant_id=first.tenant_id,
        membership_version=2,
        roles=frozenset(),
        direct_permissions=frozenset(),
    )
    service = AuthorizationService(MembershipRepository([first, revoked]))

    before_revocation = await service.resolve_human_actor(
        user_id=first.user_id,
        tenant_id=first.tenant_id,
        correlation_id="request-one",
    )
    after_revocation = await service.resolve_human_actor(
        user_id=first.user_id,
        tenant_id=first.tenant_id,
        correlation_id="request-two",
    )

    assert before_revocation.roles == frozenset({HumanRole.CASE_HANDLER})
    assert after_revocation.roles == frozenset()


@pytest.mark.asyncio
async def test_missing_active_membership_is_denied() -> None:
    from app.security.authorization import ActorResolutionError, AuthorizationService

    service = AuthorizationService(MembershipRepository([None]))

    with pytest.raises(ActorResolutionError):
        await service.resolve_human_actor(
            user_id=uuid4(), tenant_id=uuid4(), correlation_id="request-id"
        )
