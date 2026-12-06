from datetime import UTC, datetime
from uuid import uuid4

import pytest

from apps.api.app.models.retrieval_bundle import RetrievalAttempt, RetrievalBundle
from apps.api.app.repositories.retrieval_bundle_repository import RetrievalBundleRepository
from apps.worker.worker.agent.policy_bundle_reader import PostgresPolicyBundleReader
from packages.schemas.agent_types import AgentName, AgentNodeId
from packages.schemas.retrieval_types import RetrievalPurpose
from tests.unit.agent_harness.test_model_gateway import _request_and_context


async def _policy_bundle(session, context, issue_id, *, finalized=True):
    repository = RetrievalBundleRepository(session)
    bundle = await repository.create(
        RetrievalBundle(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            run_id=context.run_id,
            turn_id=context.turn_id,
            policy_issue_id=issue_id,
            purpose=RetrievalPurpose.POLICY_ISSUE.value,
            input_fingerprint="i" * 64,
            fingerprint_key_version="key-v1",
            request_signature="s" * 64,
            authorization_policy_version="policy-v1",
            logical_collections={"tenant_policy": "tenant_policy_chunks"},
            physical_collections={"tenant_policy": "tenant_policy_chunks_v1"},
            health_snapshot={"tenant_policy": "healthy"},
            embedding_config_version="embedding-v1",
            retrieval_config_version="retrieval-v1",
        )
    )
    await repository.append_attempt(
        RetrievalAttempt(
            bundle_id=bundle.bundle_id,
            attempt_number=1,
            kind="original",
            query_fingerprint="q" * 64,
            fingerprint_key_version="key-v1",
            canonicalization_version="canonical-v1",
            route_provenance={"domain": "tenant_policy"},
            timing_metadata={},
        )
    )
    if finalized:
        await repository.finalize(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            run_id=context.run_id,
            bundle_id=bundle.bundle_id,
            now=datetime.now(UTC),
        )
    return bundle


@pytest.mark.asyncio
async def test_postgres_policy_reader_returns_only_finalized_issue_bound_bundle(session) -> None:
    context, _, _ = _request_and_context()
    context = context.model_copy(update={"agent": AgentName.POLICY, "node_id": AgentNodeId.POLICY})
    issue_id = uuid4()
    bundle = await _policy_bundle(session, context, issue_id)

    provenance = await PostgresPolicyBundleReader(session).read_for_issue(
        context=context,
        issue_id=issue_id,
        bundle_id=bundle.bundle_id,
    )

    assert provenance is not None
    assert provenance.issue_id == issue_id
    assert provenance.bundle.purpose is RetrievalPurpose.POLICY_ISSUE
    assert provenance.searched_domains == {"tenant_policy"}
    assert "query_text" not in provenance.model_dump_json()


@pytest.mark.asyncio
async def test_postgres_policy_reader_rejects_cross_issue_and_unfinalized_bundle(session) -> None:
    context, _, _ = _request_and_context()
    context = context.model_copy(update={"agent": AgentName.POLICY, "node_id": AgentNodeId.POLICY})
    issue_id = uuid4()
    bundle = await _policy_bundle(session, context, issue_id)
    reader = PostgresPolicyBundleReader(session)

    assert (
        await reader.read_for_issue(context=context, issue_id=uuid4(), bundle_id=bundle.bundle_id)
    ) is None

    pending = await _policy_bundle(session, context, uuid4(), finalized=False)
    assert (
        await reader.read_for_issue(
            context=context,
            issue_id=pending.policy_issue_id,
            bundle_id=pending.bundle_id,
        )
    ) is None


@pytest.mark.asyncio
async def test_postgres_policy_reader_rejects_wrong_turn_scope(session) -> None:
    context, _, _ = _request_and_context()
    context = context.model_copy(update={"agent": AgentName.POLICY, "node_id": AgentNodeId.POLICY})
    issue_id = uuid4()
    bundle = await _policy_bundle(session, context, issue_id)
    wrong_turn = context.model_copy(update={"turn_id": uuid4()})

    assert (
        await PostgresPolicyBundleReader(session).read_for_issue(
            context=wrong_turn,
            issue_id=issue_id,
            bundle_id=bundle.bundle_id,
        )
    ) is None
