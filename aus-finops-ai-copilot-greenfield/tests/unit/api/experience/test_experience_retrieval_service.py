from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from apps.api.app.models.experience_operations import ExperienceRescanJob
from apps.api.app.models.experience_privacy import ExperiencePrivacyAssessment
from apps.api.app.models.historical_experience import (
    ExperienceApproval,
    ExperienceChunk,
    ExperienceIndexItem,
    ExperienceVersion,
    ExperienceVersionLifecycleState,
    HistoricalCaseExperience,
)
from apps.api.app.models.search_collection import SearchCollectionVersion
from apps.api.app.models.security import Tenant
from apps.api.app.services.experience_query_builder import ExperienceQueryBuilder
from apps.api.app.services.experience_retrieval_service import ExperienceRetrievalService
from packages.retrieval.experience_retriever import ExperienceMilvusCandidate


class _UnusedRetriever:
    async def search(self, **kwargs):  # pragma: no cover - validation unit test never searches
        raise AssertionError(kwargs)


@pytest.mark.asyncio
async def test_postgres_validation_hydrates_only_published_same_tenant_sanitized_chunk(session) -> None:
    tenant = Tenant()
    foreign_tenant = Tenant()
    session.add_all((tenant, foreign_tenant))
    await session.flush()
    experience = HistoricalCaseExperience(
        tenant_id=tenant.tenant_id,
        source_case_relation_ref="r" * 32,
        lifecycle_status="published",
    )
    session.add(experience)
    await session.flush()
    version = ExperienceVersion(
        experience_id=experience.experience_id,
        tenant_id=tenant.tenant_id,
        version_no=1,
        lifecycle_status="published",
        structured_content={"outcome_category": "remedy"},
        canonical_search_text="generalized outcome",
        content_hash="a" * 64,
        source_snapshot_hash="b" * 64,
    )
    session.add(version)
    await session.flush()
    privacy = ExperienceApproval(
        tenant_id=tenant.tenant_id,
        version_id=version.version_id,
        stage="privacy",
        content_hash=version.content_hash,
        actor_id=uuid4(),
        actor_role="compliance_reviewer",
        decision="approve",
        reason="approved",
    )
    knowledge = ExperienceApproval(
        tenant_id=tenant.tenant_id,
        version_id=version.version_id,
        stage="knowledge",
        content_hash=version.content_hash,
        actor_id=uuid4(),
        actor_role="knowledge_manager",
        decision="approve",
        reason="approved",
    )
    assessment = ExperiencePrivacyAssessment(
        tenant_id=tenant.tenant_id,
        version_id=version.version_id,
        detector_bundle_hash="c" * 64,
        generalization_policy_hash="d" * 64,
        residual_scan_hash="e" * 64,
        fidelity_result_hash="f" * 64,
        reidentification_policy_hash="1" * 64,
        risk_level="low",
        publishable=True,
    )
    session.add_all((privacy, knowledge, assessment))
    await session.flush()
    state = ExperienceVersionLifecycleState(
        version_id=version.version_id,
        tenant_id=tenant.tenant_id,
        experience_id=experience.experience_id,
        lifecycle_status="published",
        privacy_approval_id=privacy.approval_id,
        knowledge_approval_id=knowledge.approval_id,
        privacy_assessment_id=assessment.assessment_id,
    )
    parent = ExperienceChunk(
        tenant_id=tenant.tenant_id,
        version_id=version.version_id,
        chunk_kind="parent",
        ordinal=0,
        sanitized_text="generalized parent",
        content_hash="2" * 64,
        chunk_config_version="eval-v1",
    )
    session.add_all((state, parent))
    await session.flush()
    child = ExperienceChunk(
        tenant_id=tenant.tenant_id,
        version_id=version.version_id,
        parent_chunk_id=parent.chunk_id,
        chunk_kind="child",
        ordinal=1,
        sanitized_text="generalized historical pattern",
        content_hash="3" * 64,
        chunk_config_version="eval-v1",
    )
    collection = SearchCollectionVersion(
        family="tenant_experience_chunks",
        physical_collection="tenant_experience_chunks_eval_v1",
        schema_version="schema-v1",
        embedding_config_version="embed-v1",
        retrieval_config_version="retrieve-v1",
        build_status="ready",
        reconciliation_status="complete",
        health_status="healthy",
        version=1,
    )
    session.add_all((child, collection))
    await session.flush()
    index = ExperienceIndexItem(
        tenant_id=tenant.tenant_id,
        version_id=version.version_id,
        chunk_id=child.chunk_id,
        entity_id="entity-1",
        collection_family="tenant_experience_chunks",
        physical_collection=collection.physical_collection,
        processing_config_version="embed-v1:retrieve-v1",
        content_hash=child.content_hash,
    )
    session.add(index)
    experience.current_version_id = version.version_id
    await session.flush()
    service = ExperienceRetrievalService(
        session,
        retriever=_UnusedRetriever(),
        query_builder=ExperienceQueryBuilder(fingerprint_key=b"q" * 32, fingerprint_key_version="v1"),
    )
    candidate = ExperienceMilvusCandidate(
        entity_id=index.entity_id,
        tenant_id=tenant.tenant_id,
        chunk_id=child.chunk_id,
        parent_chunk_id=parent.chunk_id,
        experience_id=experience.experience_id,
        version_id=version.version_id,
        content_hash=child.content_hash,
        physical_collection=collection.physical_collection,
        embedding_config_version=collection.embedding_config_version,
        retrieval_config_version=collection.retrieval_config_version,
        rank=1,
    )

    accepted = await service._validate_candidate(
        tenant_id=tenant.tenant_id, candidate=candidate, collection=collection
    )
    rejected = await service._validate_candidate(
        tenant_id=foreign_tenant.tenant_id, candidate=candidate, collection=collection
    )

    assert accepted is not None
    assert accepted.sanitized_text == "generalized historical pattern"
    assert rejected is None

    session.add(
        ExperienceRescanJob(
            tenant_id=tenant.tenant_id,
            version_id=version.version_id,
            trigger_type="periodic",
            policy_version_id=uuid4(),
            available_at=datetime.now(UTC) - timedelta(seconds=1),
            status="pending",
        )
    )
    await session.flush()

    assert await service._validate_candidate(
        tenant_id=tenant.tenant_id, candidate=candidate, collection=collection
    ) is None
