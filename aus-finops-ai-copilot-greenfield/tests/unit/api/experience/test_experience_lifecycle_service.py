from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.draft import DraftVersionState
from apps.api.app.models.experience_usage import ExperienceUsage, ExperienceUsageItem
from apps.api.app.models.historical_experience import (
    ExperienceChunk,
    ExperienceIndexItem,
    ExperienceLifecycleEvent,
    ExperienceVersion,
    ExperienceVersionLifecycleState,
    HistoricalCaseExperience,
)
from apps.api.app.models.search_index import SearchIndexJob
from apps.api.app.services.draft_approval_service import DraftApprovalService
from apps.api.app.services.experience_lifecycle_service import (
    ExperienceLifecycleConflict,
    ExperienceLifecycleService,
)
from packages.schemas.drafts import DraftLifecycleStatus
from packages.schemas.experience import ExperienceLifecycleStatus
from tests.unit.approvals.conftest import (
    ApprovalReadyDraft,
    ReasonProtector,
    create_handler,
    create_reviewer,
)


async def _approve_draft(
    session: AsyncSession, *, draft: ApprovalReadyDraft, actor_factory
) -> None:
    handler = await create_handler(actor_factory, tenant_id=draft.tenant_id, case_id=draft.case_id)
    reviewer = await create_reviewer(actor_factory, tenant_id=draft.tenant_id, case_id=draft.case_id)
    service = DraftApprovalService(session, reason_protector=ReasonProtector())
    submission = await service.submit(
        actor=handler,
        draft_version_id=draft.draft_version_id,
        content_hash=draft.content_hash,
        compliance_evaluation_id=draft.compliance_evaluation_id,
        reason="submit exact draft",
        client_request_id=uuid4(),
    )
    await service.decide(
        actor=reviewer,
        submission_id=submission.submission_id,
        decision="approve",
        reason="approve exact draft",
        client_request_id=uuid4(),
    )


async def _published_experience(
    session: AsyncSession, *, draft: ApprovalReadyDraft
) -> tuple[ExperienceVersion, ExperienceVersionLifecycleState]:
    experience = HistoricalCaseExperience(
        tenant_id=draft.tenant_id,
        source_case_relation_ref="r" * 32,
        lifecycle_status=ExperienceLifecycleStatus.PUBLISHED.value,
    )
    session.add(experience)
    await session.flush()
    version = ExperienceVersion(
        experience_id=experience.experience_id,
        tenant_id=draft.tenant_id,
        version_no=1,
        lifecycle_status=ExperienceLifecycleStatus.PUBLISHED.value,
        structured_content={"product_category": "cards"},
        canonical_search_text="generalized card fee handling",
        content_hash="a" * 64,
        source_snapshot_hash="b" * 64,
    )
    session.add(version)
    await session.flush()
    state = ExperienceVersionLifecycleState(
        version_id=version.version_id,
        experience_id=experience.experience_id,
        tenant_id=draft.tenant_id,
        lifecycle_status=ExperienceLifecycleStatus.PUBLISHED.value,
    )
    session.add(state)
    session.add(
        ExperienceUsage(
            tenant_id=draft.tenant_id,
            case_id=draft.case_id,
            conversation_id=draft.conversation_id,
            turn_id=draft.turn_id,
            run_id=draft.run_id,
            agent_purpose="draft",
            request_fingerprint="c" * 64,
            request_signature={"purpose": "draft"},
            returned_count=1,
            adopted_count=1,
        )
    )
    await session.flush()
    usage = await session.scalar(select(ExperienceUsage).where(ExperienceUsage.run_id == draft.run_id))
    assert usage is not None
    session.add(
        ExperienceUsageItem(
            tenant_id=draft.tenant_id,
            usage_id=usage.usage_id,
            version_id=version.version_id,
            rank=1,
            relevance_band="applicable",
            adopted=True,
            affected_draft=True,
        )
    )
    await session.commit()
    return version, state


@pytest.mark.asyncio
async def test_suspend_immediately_invalidates_impacted_draft_approval(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    await _approve_draft(session, draft=approval_ready_draft, actor_factory=actor_factory)
    version, state = await _published_experience(session, draft=approval_ready_draft)
    reviewer = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )

    result = await ExperienceLifecycleService(session).suspend_or_withdraw(
        actor=reviewer,
        version_id=version.version_id,
        expected_state_version=state.state_version,
        target=ExperienceLifecycleStatus.SUSPENDED,
        reason_code="privacy_rescan_failed",
        operation_id=uuid4(),
    )

    current = await session.get(ExperienceVersionLifecycleState, version.version_id)
    draft_state = await session.get(DraftVersionState, approval_ready_draft.draft_version_id)
    events = list(
        await session.scalars(
            select(ExperienceLifecycleEvent).where(ExperienceLifecycleEvent.version_id == version.version_id)
        )
    )
    assert result.lifecycle_status is ExperienceLifecycleStatus.SUSPENDED
    assert result.invalidated_draft_approval_ids
    assert current is not None
    assert current.lifecycle_status == ExperienceLifecycleStatus.SUSPENDED.value
    assert current.state_version == 2
    assert draft_state is not None
    assert draft_state.lifecycle_status == DraftLifecycleStatus.SUPERSEDED.value
    assert events[0].reason_code == "privacy_rescan_failed"


@pytest.mark.asyncio
async def test_stale_lifecycle_version_is_rejected(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    version, _ = await _published_experience(session, draft=approval_ready_draft)
    reviewer = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )

    with pytest.raises(ExperienceLifecycleConflict, match="stale"):
        await ExperienceLifecycleService(session).suspend_or_withdraw(
            actor=reviewer,
            version_id=version.version_id,
            expected_state_version=2,
            target=ExperienceLifecycleStatus.SUSPENDED,
            reason_code="privacy_rescan_failed",
            operation_id=uuid4(),
        )


@pytest.mark.asyncio
async def test_suspend_schedules_idempotent_milvus_delete_jobs(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    version, state = await _published_experience(session, draft=approval_ready_draft)
    chunk = ExperienceChunk(
        tenant_id=version.tenant_id,
        version_id=version.version_id,
        chunk_kind="child",
        ordinal=1,
        sanitized_text="generalized",
        content_hash="d" * 64,
        chunk_config_version="chunk-v1",
    )
    session.add(chunk)
    await session.flush()
    session.add(
        ExperienceIndexItem(
            tenant_id=version.tenant_id,
            version_id=version.version_id,
            chunk_id=chunk.chunk_id,
            entity_id="e" * 64,
            collection_family="tenant_experience_chunks",
            physical_collection="tenant_experience_chunks_v1",
            processing_config_version="embed-v1:retrieve-v1",
            content_hash=chunk.content_hash,
        )
    )
    await session.flush()
    reviewer = await create_reviewer(
        actor_factory, tenant_id=approval_ready_draft.tenant_id, case_id=approval_ready_draft.case_id
    )
    await ExperienceLifecycleService(session).suspend_or_withdraw(
        actor=reviewer,
        version_id=version.version_id,
        expected_state_version=state.state_version,
        target=ExperienceLifecycleStatus.WITHDRAWN,
        reason_code="privacy_incident",
        operation_id=uuid4(),
    )
    jobs = tuple(await session.scalars(select(SearchIndexJob)))
    events = tuple(await session.scalars(select(OutboxEvent)))
    assert len(jobs) == len(events) == 1
    assert jobs[0].operation == "delete_chunk"
    assert events[0].reference_id == jobs[0].job_id
