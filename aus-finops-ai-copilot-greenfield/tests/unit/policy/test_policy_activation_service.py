from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.policy import (
    PolicyVersionLifecycleEvent,
    PolicyVersionLifecycleState,
    TenantPolicy,
    TenantPolicyVersion,
)
from apps.api.app.models.search_index import SourceIndexManifest
from apps.api.app.models.security import Tenant
from apps.api.app.services.draft_invalidation_service import DraftInvalidationService
from apps.api.app.services.policy_activation_service import (
    PolicyActivationConflict,
    PolicyActivationService,
)


async def _pending_index(session: AsyncSession) -> tuple[TenantPolicy, TenantPolicyVersion, SourceIndexManifest]:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    policy = TenantPolicy(tenant_id=tenant.tenant_id, title="Cards", product_area="cards", jurisdiction="AU", lifecycle_status="active", created_by=uuid4(), version=1)
    session.add(policy)
    await session.flush()
    version = TenantPolicyVersion(tenant_id=tenant.tenant_id, policy_id=policy.policy_id, source_id=uuid4(), source_version_id=uuid4(), version_number=1, effective_from=datetime(2026, 1, 1, tzinfo=UTC).date(), approval_status="approved", activation_status="pending_index", content_hash="a" * 64)
    session.add(version)
    await session.flush()
    policy.pending_policy_version_id = version.policy_version_id
    state = PolicyVersionLifecycleState(policy_version_id=version.policy_version_id, tenant_id=tenant.tenant_id, policy_id=policy.policy_id, source_version_id=version.source_version_id, approval_status="approved", activation_status="pending_index")
    manifest = SourceIndexManifest(tenant_id=tenant.tenant_id, source_id=version.source_id, source_version_id=version.source_version_id, expected_child_count=1, aggregate_identity_hash="a" * 64, aggregate_content_hash="a" * 64, collection_family="tenant_policy_chunks", physical_collection="tenant_policy_chunks_v1", embedding_config_version="embedding-v1", retrieval_config_version="retrieval-v1", reconciliation_status="complete", searchable_verified_count=1, proof_at=datetime(2026, 8, 17, tzinfo=UTC))
    session.add_all((state, manifest, PolicyVersionLifecycleEvent(policy_version_id=version.policy_version_id, event_number=1, event_type="approved", approval_status="approved", activation_status="pending_index", actor_id=None, reason_code="reviewed")))
    await session.commit()
    return policy, version, manifest


@pytest.mark.asyncio
async def test_activation_requires_reconciled_source_and_switches_current_policy_version(session: AsyncSession) -> None:
    policy, version, manifest = await _pending_index(session)
    tenant_id, policy_id, source_version_id = policy.tenant_id, policy.policy_id, version.source_version_id

    active = await PolicyActivationService(session).activate_verified_version(tenant_id=tenant_id, policy_id=policy_id, source_version_id=source_version_id, reconciliation_id=manifest.manifest_id, expected_policy_version=1)

    assert active.activation_status.value == "active"
    assert policy.current_policy_version_id == version.policy_version_id
    assert policy.pending_policy_version_id is None
    assert policy.version == 2


@pytest.mark.asyncio
async def test_activation_rejects_incomplete_reconciliation(session: AsyncSession) -> None:
    policy, version, manifest = await _pending_index(session)
    manifest.searchable_verified_count = 0
    await session.commit()

    with pytest.raises(PolicyActivationConflict, match="reconciliation"):
        await PolicyActivationService(session).activate_verified_version(tenant_id=policy.tenant_id, policy_id=policy.policy_id, source_version_id=version.source_version_id, reconciliation_id=manifest.manifest_id, expected_policy_version=1)


@pytest.mark.asyncio
async def test_activation_invalidates_approvals_for_the_superseded_policy_version(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy, pending, manifest = await _pending_index(session)
    current = TenantPolicyVersion(
        tenant_id=policy.tenant_id,
        policy_id=policy.policy_id,
        source_id=uuid4(),
        source_version_id=uuid4(),
        version_number=1,
        effective_from=datetime(2025, 1, 1, tzinfo=UTC).date(),
        approval_status="approved",
        activation_status="active",
        content_hash="b" * 64,
    )
    session.add(current)
    await session.flush()
    session.add(
        PolicyVersionLifecycleState(
            policy_version_id=current.policy_version_id,
            tenant_id=policy.tenant_id,
            policy_id=policy.policy_id,
            source_version_id=current.source_version_id,
            approval_status="approved",
            activation_status="active",
        )
    )
    policy.current_policy_version_id = current.policy_version_id
    pending.version_number = 2
    await session.commit()
    captured: dict[str, object] = {}

    async def capture_invalidation(self, **kwargs: object) -> tuple[UUID, ...]:
        del self
        captured.update(kwargs)
        return ()

    monkeypatch.setattr(
        DraftInvalidationService,
        "invalidate_for_dependency_change",
        capture_invalidation,
    )

    await PolicyActivationService(session).activate_verified_version(
        tenant_id=policy.tenant_id,
        policy_id=policy.policy_id,
        source_version_id=pending.source_version_id,
        reconciliation_id=manifest.manifest_id,
        expected_policy_version=1,
    )

    assert captured["dependency_type"] == "policy_version"
    assert captured["dependency_id"] == current.policy_version_id
    assert captured["dependency_version"] == current.version_number
    assert captured["operation_id"] == manifest.manifest_id
