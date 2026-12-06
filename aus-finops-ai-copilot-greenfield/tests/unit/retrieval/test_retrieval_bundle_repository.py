from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.retrieval_bundle import (
    RetrievalAttempt,
    RetrievalBundle,
    RetrievalCandidate,
    RetrievalCandidateValidation,
    RetrievalSelection,
)
from apps.api.app.repositories.retrieval_bundle_repository import (
    RetrievalBundleRepository,
    RetrievalBundleStateError,
)


async def _finalized_bundle(session: AsyncSession) -> RetrievalBundle:
    repository = RetrievalBundleRepository(session)
    bundle = await repository.create(
        RetrievalBundle(
            tenant_id=uuid4(),
            case_id=uuid4(),
            run_id=uuid4(),
            turn_id=uuid4(),
            purpose="case_qa",
            input_fingerprint="input-fingerprint",
            fingerprint_key_version="key-v1",
            request_signature="request-signature",
            authorization_policy_version="policy-v1",
            logical_collections={"case_attachment": "case_attachment_chunks"},
            physical_collections={"case_attachment": "case_attachment_chunks_v1"},
            health_snapshot={"case_attachment": "healthy"},
            embedding_config_version="embedding-v1",
            retrieval_config_version="retrieval-v1",
        )
    )
    attempt = await repository.append_attempt(
        RetrievalAttempt(
            bundle_id=bundle.bundle_id,
            attempt_number=1,
            kind="original",
            query_fingerprint="query-fingerprint",
            fingerprint_key_version="key-v1",
            canonicalization_version="canonical-v1",
            route_provenance={"route": "hybrid"},
            timing_metadata={"elapsed_ms": 3},
        )
    )
    candidate = await repository.append_candidate(
        RetrievalCandidate(
            attempt_id=attempt.attempt_id,
            entity_id="entity-1",
            chunk_id=uuid4(),
            parent_chunk_id=uuid4(),
            source_id=uuid4(),
            source_version_id=uuid4(),
            content_hash="a" * 64,
            domain="case_attachment",
            fused_rank=1,
            score_observations={"fused": {"availability": "not_exposed"}},
            physical_collection="case_attachment_chunks_v1",
            embedding_config_version="embedding-v1",
            retrieval_config_version="retrieval-v1",
        )
    )
    await repository.append_validation(
        RetrievalCandidateValidation(
            candidate_id=candidate.candidate_id,
            accepted=True,
            validation_version=1,
        )
    )
    await repository.append_selection(
        RetrievalSelection(
            bundle_id=bundle.bundle_id,
            candidate_id=candidate.candidate_id,
            child_chunk_id=candidate.chunk_id,
            parent_chunk_id=candidate.parent_chunk_id,
            neighbor_chunk_ids=[],
            source_id=candidate.source_id,
            source_version_id=candidate.source_version_id,
            content_hash=candidate.content_hash,
            rerank_observation={"availability": "not_collected"},
            coverage_role="primary",
            selection_order=1,
            token_estimate=12,
            citation_ref="source:page:1",
        )
    )
    return await repository.finalize(
        tenant_id=bundle.tenant_id,
        case_id=bundle.case_id,
        run_id=bundle.run_id,
        bundle_id=bundle.bundle_id,
        now=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_finalized_bundle_hydrates_only_from_the_trusted_scope(session: AsyncSession) -> None:
    bundle = await _finalized_bundle(session)
    repository = RetrievalBundleRepository(session)

    projection = await repository.hydration_projection(
        tenant_id=bundle.tenant_id,
        case_id=bundle.case_id,
        run_id=bundle.run_id,
        bundle_id=bundle.bundle_id,
    )

    assert projection is not None
    assert projection.bundle.integrity_hash == bundle.integrity_hash
    assert projection.bundle.selected_chunk_ids == (projection.selections[0].child_chunk_id,)
    assert "query_text" not in projection.model_dump_json()
    assert (
        await repository.hydration_projection(
            tenant_id=uuid4(),
            case_id=bundle.case_id,
            run_id=bundle.run_id,
            bundle_id=bundle.bundle_id,
        )
        is None
    )


@pytest.mark.asyncio
async def test_finalized_bundle_rejects_new_attempts_and_persisted_query_text(
    session: AsyncSession,
) -> None:
    bundle = await _finalized_bundle(session)
    repository = RetrievalBundleRepository(session)

    with pytest.raises(RetrievalBundleStateError, match="immutable"):
        await repository.append_attempt(
            RetrievalAttempt(
                bundle_id=bundle.bundle_id,
                attempt_number=2,
                kind="controlled_rewrite",
                parent_attempt_id=uuid4(),
                query_fingerprint="second-fingerprint",
                fingerprint_key_version="key-v1",
                canonicalization_version="canonical-v1",
                rewrite_reason_code="coverage_gap",
                route_provenance={"route": "hybrid"},
                timing_metadata={},
            )
        )

    unfinalized = RetrievalBundle(
        tenant_id=uuid4(),
        case_id=uuid4(),
        run_id=uuid4(),
        turn_id=uuid4(),
        purpose="case_qa",
        input_fingerprint="input-fingerprint",
        fingerprint_key_version="key-v1",
        request_signature="request-signature",
        authorization_policy_version="policy-v1",
        logical_collections={},
        physical_collections={},
        health_snapshot={"query_text": "must never be durable"},
        embedding_config_version="embedding-v1",
        retrieval_config_version="retrieval-v1",
    )
    with pytest.raises(RetrievalBundleStateError, match="text content"):
        await repository.create(unfinalized)
