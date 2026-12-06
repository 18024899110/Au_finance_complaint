from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from apps.api.app.domain.historical_experience.chunking import ExperienceChunkProfile
from apps.api.app.models.experience_privacy import ExperiencePrivacyAssessment
from apps.api.app.models.historical_experience import (
    ExperienceApproval,
    ExperienceChunk,
    ExperienceIndexItem,
    ExperienceVersion,
    ExperienceVersionLifecycleState,
    HistoricalCaseExperience,
)
from apps.api.app.models.search_collection import (
    SearchCollectionFamilyState,
    SearchCollectionVersion,
)
from apps.api.app.models.search_index import SearchIndexJob, SourceIndexManifest
from apps.api.app.models.security import Tenant
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.experience_publication_service import (
    ExperiencePublicationConflict,
    ExperiencePublicationService,
)
from packages.schemas.experience import ExperienceLifecycleStatus
from packages.schemas.search_index_types import SearchCollectionFamily, SearchIndexOperation


def _actor(tenant_id):
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({HumanRole.KNOWLEDGE_MANAGER}),
        direct_permissions=frozenset(),
        correlation_id="test",
    )


async def _pending_version(session):
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    experience = HistoricalCaseExperience(
        tenant_id=tenant.tenant_id,
        source_case_relation_ref="x" * 32,
        lifecycle_status=ExperienceLifecycleStatus.KNOWLEDGE_REVIEW_PENDING.value,
    )
    session.add(experience)
    await session.flush()
    version = ExperienceVersion(
        experience_id=experience.experience_id,
        tenant_id=tenant.tenant_id,
        version_no=1,
        lifecycle_status=ExperienceLifecycleStatus.KNOWLEDGE_REVIEW_PENDING.value,
        structured_content={"product_category": "cards"},
        canonical_search_text="generalized card fee review outcome and remedy",
        content_hash="a" * 64,
        source_snapshot_hash="b" * 64,
    )
    session.add(version)
    await session.flush()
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
    session.add(assessment)
    await session.flush()
    privacy = ExperienceApproval(
        tenant_id=tenant.tenant_id,
        version_id=version.version_id,
        stage="privacy",
        content_hash=version.content_hash,
        actor_id=uuid4(),
        actor_role="compliance_reviewer",
        decision="approve",
        reason="passed",
    )
    session.add(privacy)
    state = ExperienceVersionLifecycleState(
        version_id=version.version_id,
        tenant_id=tenant.tenant_id,
        experience_id=experience.experience_id,
        lifecycle_status=ExperienceLifecycleStatus.KNOWLEDGE_REVIEW_PENDING.value,
        privacy_approval_id=privacy.approval_id,
        privacy_assessment_id=assessment.assessment_id,
    )
    session.add(state)
    await session.flush()
    return tenant, experience, version, privacy, state


async def _active_collection(session):
    collection = SearchCollectionVersion(
        family=SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value,
        physical_collection="tenant_experience_chunks_eval_v1",
        schema_version="schema-v1",
        embedding_config_version="embedding-eval-v1",
        retrieval_config_version="retrieval-eval-v1",
        build_status="ready",
        reconciliation_status="complete",
        health_status="healthy",
        version=1,
    )
    session.add(collection)
    await session.flush()
    session.add(
        SearchCollectionFamilyState(
            family=SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value,
            current_collection_version_id=collection.collection_version_id,
            current_physical_collection=collection.physical_collection,
            version=1,
        )
    )
    await session.flush()
    return collection


@pytest.mark.asyncio
async def test_knowledge_approval_chunks_jobs_and_outbox_are_staged_together(session) -> None:
    tenant, experience, version, privacy, state = await _pending_version(session)
    await _active_collection(session)
    service = ExperiencePublicationService(
        session,
        chunk_profile=ExperienceChunkProfile(config_version="experience-chunk-eval-v1", max_characters=18),
    )

    result = await service.approve_knowledge_and_schedule_index(
        actor=_actor(tenant.tenant_id),
        version_id=version.version_id,
        expected_content_hash=version.content_hash,
        privacy_approval_id=privacy.approval_id,
        reason_code="knowledge_quality_passed",
        operation_id=uuid4(),
        now=datetime.now().astimezone(),
    )

    chunks = tuple(await session.scalars(select(ExperienceChunk).where(ExperienceChunk.version_id == version.version_id)))
    jobs = tuple(await session.scalars(select(SearchIndexJob).where(SearchIndexJob.source_version_id == version.version_id)))
    manifests = tuple(await session.scalars(select(SourceIndexManifest).where(SourceIndexManifest.source_version_id == version.version_id)))
    assert result.lifecycle_status is ExperienceLifecycleStatus.INDEXING_PENDING
    assert state.lifecycle_status == ExperienceLifecycleStatus.INDEXING_PENDING.value
    assert experience.pending_version_id == version.version_id
    assert len(chunks) > 1
    assert len([chunk for chunk in chunks if chunk.chunk_kind == "parent"]) == 1
    assert len(jobs) == len(result.index_job_ids)
    assert any(job.operation == SearchIndexOperation.RECONCILE_SOURCE.value for job in jobs)
    assert len(manifests) == 1
    assert all(job.source_id == experience.experience_id for job in jobs)
    assert all(job.source_version_id == version.version_id for job in jobs)


@pytest.mark.asyncio
async def test_publication_fails_closed_without_a_governed_collection(session) -> None:
    tenant, _, version, privacy, state = await _pending_version(session)
    service = ExperiencePublicationService(
        session,
        chunk_profile=ExperienceChunkProfile(config_version="experience-chunk-eval-v1", max_characters=18),
    )

    with pytest.raises(ExperiencePublicationConflict, match="collection_not_active"):
        await service.approve_knowledge_and_schedule_index(
            actor=_actor(tenant.tenant_id),
            version_id=version.version_id,
            expected_content_hash=version.content_hash,
            privacy_approval_id=privacy.approval_id,
            reason_code="knowledge_quality_passed",
            operation_id=uuid4(),
        )

    assert state.lifecycle_status == ExperienceLifecycleStatus.KNOWLEDGE_REVIEW_PENDING.value
    assert not tuple(await session.scalars(select(ExperienceChunk).where(ExperienceChunk.version_id == version.version_id)))


@pytest.mark.asyncio
async def test_reconciliation_is_required_before_experience_becomes_published(session) -> None:
    tenant, experience, version, privacy, _ = await _pending_version(session)
    await _active_collection(session)
    service = ExperiencePublicationService(
        session,
        chunk_profile=ExperienceChunkProfile(config_version="experience-chunk-eval-v1", max_characters=18),
    )
    publication = await service.approve_knowledge_and_schedule_index(
        actor=_actor(tenant.tenant_id),
        version_id=version.version_id,
        expected_content_hash=version.content_hash,
        privacy_approval_id=privacy.approval_id,
        reason_code="knowledge_quality_passed",
        operation_id=uuid4(),
    )
    jobs = tuple(
        await session.scalars(
            select(SearchIndexJob).where(SearchIndexJob.source_version_id == version.version_id)
        )
    )
    for job in jobs:
        if job.operation == SearchIndexOperation.UPSERT_CHUNK.value:
            job.status = "completed"
    manifest = await session.scalar(
        select(SourceIndexManifest).where(SourceIndexManifest.source_version_id == version.version_id)
    )
    assert manifest is not None
    manifest.reconciliation_status = "complete"
    manifest.proof_at = datetime.now().astimezone()
    manifest.searchable_verified_count = manifest.expected_child_count
    await session.flush()

    with pytest.raises(ExperiencePublicationConflict, match="reconciliation_not_complete"):
        await service.activate_after_index_reconciliation(
            tenant_id=tenant.tenant_id,
            version_id=version.version_id,
            reconciliation_id=uuid4(),
            operation_id=uuid4(),
        )

    await service.activate_after_index_reconciliation(
        tenant_id=tenant.tenant_id,
        version_id=version.version_id,
        reconciliation_id=manifest.manifest_id,
        operation_id=uuid4(),
    )
    state = await session.get(ExperienceVersionLifecycleState, version.version_id)
    items = tuple(
        await session.scalars(select(ExperienceIndexItem).where(ExperienceIndexItem.version_id == version.version_id))
    )
    assert state is not None
    assert state.lifecycle_status == ExperienceLifecycleStatus.PUBLISHED.value
    assert len(items) == len([job for job in jobs if job.operation == SearchIndexOperation.UPSERT_CHUNK.value])
    assert experience.current_version_id == version.version_id
    assert publication.lifecycle_status is ExperienceLifecycleStatus.INDEXING_PENDING
