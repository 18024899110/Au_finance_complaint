from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import RunOperation
from apps.api.app.models.draft import DraftBasisItem, DraftBasisSnapshot
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.draft_basis_service import (
    DraftBasisScopeError,
    DraftBasisService,
    DraftBasisValidationError,
)
from packages.schemas.agent_types import AgentName
from tests.unit.agent_harness.test_harness_services import _run_and_context


def _actor(tenant_id: UUID) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.AGENT,
        user_id=None,
        tenant_id=tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="draft-basis-test",
    )


async def _evidence(
    session: AsyncSession, *, tenant_id: UUID, case_id: UUID, claim_type: str = "fact_claim"
) -> EvidenceItem:
    item = EvidenceItem(
        tenant_id=tenant_id,
        case_id=case_id,
        source_id=uuid4(),
        source_version_id=uuid4(),
        statement="A controlled Evidence statement.",
        claim_type=claim_type,
        verification_status="verified",
        materiality="medium",
        created_by_type="system",
        content_hash=uuid4().hex * 2,
        version=1,
    )
    session.add(item)
    await session.flush()
    return item


@pytest.mark.asyncio
async def test_capture_uses_only_active_current_case_evidence_and_replays_operation(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
        fact = await _evidence(session, tenant_id=tenant_id, case_id=context.case_id)
        policy = await _evidence(
            session, tenant_id=tenant_id, case_id=context.case_id, claim_type="policy_rule"
        )
        fact_id = fact.evidence_id
        policy_id = policy.evidence_id

    service = DraftBasisService(session)
    first = await service.capture(
        actor=_actor(tenant_id),
        trusted_context=context,
        fact_evidence_ids=(fact_id,),
        policy_evidence_ids=(policy_id,),
        policy_applicability_signature="a" * 64,
        operation_id=context.operation_id,
    )
    replay = await service.capture(
        actor=_actor(tenant_id),
        trusted_context=context,
        fact_evidence_ids=(fact_id,),
        policy_evidence_ids=(policy_id,),
        policy_applicability_signature="a" * 64,
        operation_id=context.operation_id,
    )

    assert replay == first
    snapshots = list(await session.scalars(select(DraftBasisSnapshot)))
    items = list(await session.scalars(select(DraftBasisItem)))
    operations = list(await session.scalars(select(RunOperation)))
    assert [(snapshot.case_id, snapshot.case_version) for snapshot in snapshots] == [
        (context.case_id, 1)
    ]
    assert {(item.evidence_id, item.citation_role) for item in items} == {
        (fact_id, "fact"),
        (policy_id, "policy"),
    }
    assert [(item.node_id, item.result_id) for item in operations] == [
        ("draft", first.snapshot_id)
    ]


@pytest.mark.asyncio
async def test_capture_rejects_wrong_role_cross_case_and_mismatched_operation(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
        fact = await _evidence(session, tenant_id=tenant_id, case_id=context.case_id)
        other_case = uuid4()
        other = await _evidence(session, tenant_id=tenant_id, case_id=other_case)
        fact_id = fact.evidence_id
        other_id = other.evidence_id

    service = DraftBasisService(session)
    with pytest.raises(DraftBasisValidationError, match="required policy role"):
        await service.capture(
            actor=_actor(tenant_id),
            trusted_context=context,
            fact_evidence_ids=(),
            policy_evidence_ids=(fact_id,),
            policy_applicability_signature="a" * 64,
            operation_id=context.operation_id,
        )
    with pytest.raises(DraftBasisValidationError, match="not active"):
        await service.capture(
            actor=_actor(tenant_id),
            trusted_context=context,
            fact_evidence_ids=(other_id,),
            policy_evidence_ids=(),
            policy_applicability_signature="a" * 64,
            operation_id=context.operation_id,
        )
    with pytest.raises(DraftBasisScopeError, match="operation ID"):
        await service.capture(
            actor=_actor(tenant_id),
            trusted_context=context,
            fact_evidence_ids=(fact_id,),
            policy_evidence_ids=(),
            policy_applicability_signature="a" * 64,
            operation_id=uuid4(),
        )


@pytest.mark.asyncio
async def test_basis_freshness_detects_case_and_evidence_changes(session: AsyncSession) -> None:
    async with session.begin():
        context, tenant_id = await _run_and_context(session, agent=AgentName.DRAFT)
        fact = await _evidence(session, tenant_id=tenant_id, case_id=context.case_id)
        fact_id = fact.evidence_id

    service = DraftBasisService(session)
    captured = await service.capture(
        actor=_actor(tenant_id),
        trusted_context=context,
        fact_evidence_ids=(fact_id,),
        policy_evidence_ids=(),
        policy_applicability_signature="a" * 64,
        operation_id=context.operation_id,
    )
    assert (
        await service.assert_fresh(
            snapshot_id=captured.snapshot_id, tenant_id=tenant_id, case_id=context.case_id
        )
    ).fresh
    await session.rollback()

    async with session.begin():
        item = await session.get(EvidenceItem, fact_id)
        assert item is not None
        item.lifecycle_status = "superseded"
        item.version = 2
    stale = await service.assert_fresh(
        snapshot_id=captured.snapshot_id, tenant_id=tenant_id, case_id=context.case_id
    )

    assert not stale.fresh
    assert stale.reason_codes == ("evidence_unavailable",)
    assert stale.changed_evidence_ids == (fact_id,)
    await session.rollback()
    with pytest.raises(DraftBasisScopeError, match="unavailable"):
        await service.assert_fresh(
            snapshot_id=captured.snapshot_id, tenant_id=uuid4(), case_id=context.case_id
        )
