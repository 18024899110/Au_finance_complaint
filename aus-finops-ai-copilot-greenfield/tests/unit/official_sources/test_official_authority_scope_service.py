from __future__ import annotations

from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotLifecycleState,
    OfficialSourceAllowlist,
)
from apps.api.app.models.security import Decision, Tenant
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.official_authority_scope_service import (
    OfficialAuthorityScopeConflict,
    OfficialAuthorityScopeProposal,
    OfficialAuthorityScopeService,
)


def _actor(*, tenant_id: UUID, user_id: UUID | None = None, roles: frozenset[HumanRole]) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=user_id or uuid4(),
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=roles,
        direct_permissions=frozenset(),
        correlation_id="official-authority-scope-test",
    )


async def _active_source(session: AsyncSession, *, jurisdiction: str = "AU") -> OfficialSourceAllowlist:
    source = OfficialSourceAllowlist(
        authority="ASIC",
        jurisdiction=jurisdiction,
        lifecycle_status="active",
        version=1,
    )
    session.add(source)
    await session.flush()
    snapshot = OfficialSnapshot(
        source_id=source.source_id,
        source_version_id=uuid4(),
        authority=source.authority,
        jurisdiction=jurisdiction,
        snapshot_version=1,
        effective_from=date(2026, 1, 1),
        sanitized_object_ref="sanitized/official/source-v1.pdf",
        approval_status="approved",
        activation_status="active",
        content_hash="a" * 64,
    )
    session.add(snapshot)
    await session.flush()
    session.add(
        OfficialSnapshotLifecycleState(
            snapshot_id=snapshot.snapshot_id,
            source_id=source.source_id,
            source_version_id=snapshot.source_version_id,
            approval_status="approved",
            activation_status="active",
            version=1,
        )
    )
    source.current_snapshot_id = snapshot.snapshot_id
    await session.commit()
    return source


@pytest.mark.asyncio
async def test_distinct_knowledge_manager_and_reviewer_activate_an_exact_official_scope(
    session: AsyncSession,
) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.commit()
    source = await _active_source(session)
    proposer = _actor(tenant_id=tenant.tenant_id, roles=frozenset({HumanRole.KNOWLEDGE_MANAGER}))
    reviewer = _actor(tenant_id=tenant.tenant_id, roles=frozenset({HumanRole.COMPLIANCE_REVIEWER}))
    service = OfficialAuthorityScopeService(session)

    proposed, request_id = await service.propose(
        actor=proposer,
        proposal=OfficialAuthorityScopeProposal(
            product_area="credit_cards", jurisdiction="au", source_ids=(source.source_id,)
        ),
    )
    assert proposed.configuration_version == 1

    activated = await service.decide(
        actor=reviewer, approval_request_id=request_id, decision=Decision.APPROVE, reason="reviewed"
    )

    assert activated is not None
    assert activated.source_ids == (source.source_id,)
    assert await service.resolve(product_area="credit_cards", jurisdiction="AU") == activated


@pytest.mark.asyncio
async def test_same_person_cannot_propose_and_approve_an_official_scope(session: AsyncSession) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.commit()
    source = await _active_source(session)
    user_id = uuid4()
    proposer = _actor(
        tenant_id=tenant.tenant_id,
        user_id=user_id,
        roles=frozenset({HumanRole.KNOWLEDGE_MANAGER, HumanRole.COMPLIANCE_REVIEWER}),
    )
    service = OfficialAuthorityScopeService(session)
    _, request_id = await service.propose(
        actor=proposer,
        proposal=OfficialAuthorityScopeProposal(
            product_area="credit_cards", jurisdiction="AU", source_ids=(source.source_id,)
        ),
    )

    with pytest.raises(AuthorizationDenied, match="proposer"):
        await service.decide(
            actor=proposer, approval_request_id=request_id, decision=Decision.APPROVE, reason="self review"
        )


@pytest.mark.asyncio
async def test_scope_rejects_a_source_without_an_approved_active_current_snapshot(
    session: AsyncSession,
) -> None:
    tenant = Tenant()
    session.add(tenant)
    source = OfficialSourceAllowlist(authority="ASIC", jurisdiction="AU", lifecycle_status="active", version=1)
    session.add(source)
    await session.commit()
    service = OfficialAuthorityScopeService(session)
    proposer = _actor(tenant_id=tenant.tenant_id, roles=frozenset({HumanRole.KNOWLEDGE_MANAGER}))

    with pytest.raises(OfficialAuthorityScopeConflict, match="snapshot_not_active"):
        await service.propose(
            actor=proposer,
            proposal=OfficialAuthorityScopeProposal(
                product_area="credit_cards", jurisdiction="AU", source_ids=(source.source_id,)
            ),
        )


@pytest.mark.asyncio
async def test_only_knowledge_managers_may_propose_scopes(session: AsyncSession) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.commit()
    source = await _active_source(session)
    administrator = _actor(
        tenant_id=tenant.tenant_id, roles=frozenset({HumanRole.SYSTEM_ADMINISTRATOR})
    )

    with pytest.raises(AuthorizationDenied, match="knowledge_manager_required"):
        await OfficialAuthorityScopeService(session).propose(
            actor=administrator,
            proposal=OfficialAuthorityScopeProposal(
                product_area="credit_cards", jurisdiction="AU", source_ids=(source.source_id,)
            ),
        )
