from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.search_collection import (
    SearchCollectionFamilyState,
    SearchCollectionVersion,
)
from apps.api.app.repositories.search_collection_repository import SearchCollectionRepository
from packages.schemas.search_index_types import SearchCollectionFamily


async def _candidate(session: AsyncSession, *, physical_collection: str) -> SearchCollectionVersion:
    candidate = SearchCollectionVersion(
        family=SearchCollectionFamily.TENANT_POLICY_CHUNKS.value,
        physical_collection=physical_collection,
        schema_version="schema-v1",
        embedding_config_version="embedding-v1",
        retrieval_config_version="retrieval-v1",
        build_status="ready",
        reconciliation_status="complete",
        gold_set_report_ref="gold-v1",
        security_report_ref="security-v1",
        capacity_report_ref="capacity-v1",
        health_status="healthy",
        version=1,
    )
    session.add(candidate)
    await session.flush()
    return candidate


@pytest.mark.asyncio
async def test_alias_activation_requires_distinct_approvers_and_atomically_updates_state(
    session: AsyncSession,
) -> None:
    candidate = await _candidate(session, physical_collection="tenant_policy_chunks_v1")
    session.add(
        SearchCollectionFamilyState(
            family=SearchCollectionFamily.TENANT_POLICY_CHUNKS.value,
            version=1,
        )
    )
    await session.flush()
    repository = SearchCollectionRepository(session)
    first_approver = uuid4()
    activation = await repository.propose_activation(
        family=SearchCollectionFamily.TENANT_POLICY_CHUNKS,
        candidate_collection_version_id=candidate.collection_version_id,
        first_approver_user_id=first_approver,
        first_approval_ref=uuid4(),
        hard_gate_snapshot_hash="a" * 64,
    )

    assert (
        await repository.approve_second(
            activation_id=activation.activation_id,
            second_approver_user_id=first_approver,
            second_approval_ref=uuid4(),
            expected_version=activation.version,
        )
        is None
    )
    approved = await repository.approve_second(
        activation_id=activation.activation_id,
        second_approver_user_id=uuid4(),
        second_approval_ref=uuid4(),
        expected_version=activation.version,
    )
    assert approved is not None
    with pytest.raises(PermissionError):
        await repository.execute_activation(
            activation_id=activation.activation_id,
            expected_version=approved.version,
            executed_by="svc_milvus_worker",
            execution_receipt={},
            now=datetime.now(UTC),
        )
    state = await repository.execute_activation(
        activation_id=activation.activation_id,
        expected_version=approved.version,
        executed_by="svc_milvus_collection_admin",
        execution_receipt={"strong_readback": "passed"},
        now=datetime.now(UTC),
    )

    assert state is not None
    assert state.current_version_id == candidate.collection_version_id
    assert state.current_physical_collection == candidate.physical_collection
    assert state.state_version == 2


@pytest.mark.asyncio
async def test_alias_execution_rejects_a_stale_current_pointer(session: AsyncSession) -> None:
    current = await _candidate(session, physical_collection="tenant_policy_chunks_v1")
    candidate = await _candidate(session, physical_collection="tenant_policy_chunks_v2")
    state = SearchCollectionFamilyState(
        family=SearchCollectionFamily.TENANT_POLICY_CHUNKS.value,
        current_collection_version_id=current.collection_version_id,
        current_physical_collection=current.physical_collection,
        version=3,
    )
    session.add(state)
    await session.flush()
    repository = SearchCollectionRepository(session)
    activation = await repository.propose_activation(
        family=SearchCollectionFamily.TENANT_POLICY_CHUNKS,
        candidate_collection_version_id=candidate.collection_version_id,
        first_approver_user_id=uuid4(),
        first_approval_ref=uuid4(),
        hard_gate_snapshot_hash="b" * 64,
    )
    approved = await repository.approve_second(
        activation_id=activation.activation_id,
        second_approver_user_id=uuid4(),
        second_approval_ref=uuid4(),
        expected_version=activation.version,
    )
    assert approved is not None
    state.current_collection_version_id = uuid4()
    state.version += 1
    await session.flush()

    result = await repository.execute_activation(
        activation_id=activation.activation_id,
        expected_version=approved.version,
        executed_by="svc_milvus_collection_admin",
        execution_receipt={"strong_readback": "passed"},
        now=datetime.now(UTC),
    )

    assert result is None
