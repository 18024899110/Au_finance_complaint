from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.experience_operations import (
    ExperienceRescanAssessment,
    ExperienceRescanJob,
)
from apps.api.app.models.historical_experience import (
    ExperienceVersion,
    ExperienceVersionLifecycleState,
    HistoricalCaseExperience,
)
from apps.api.app.models.security import Tenant
from apps.api.app.services.experience_rescan_service import ExperienceRescanService
from packages.schemas.experience import ExperienceRescanAssessmentResult, PrivacyRiskLevel


async def _rescan_job(session, *, status: str = "pending", available_at: datetime | None = None):
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    experience = HistoricalCaseExperience(
        tenant_id=tenant.tenant_id, source_case_relation_ref="r" * 32, lifecycle_status="published"
    )
    session.add(experience)
    await session.flush()
    version = ExperienceVersion(
        experience_id=experience.experience_id,
        tenant_id=tenant.tenant_id,
        version_no=1,
        lifecycle_status="published",
        structured_content={"outcome_category": "remedy"},
        canonical_search_text="generalized pattern",
        content_hash="a" * 64,
        source_snapshot_hash="b" * 64,
    )
    session.add(version)
    await session.flush()
    state = ExperienceVersionLifecycleState(
        version_id=version.version_id,
        tenant_id=tenant.tenant_id,
        experience_id=experience.experience_id,
        lifecycle_status="published",
    )
    session.add(state)
    await session.flush()
    job = ExperienceRescanJob(
        tenant_id=tenant.tenant_id,
        version_id=version.version_id,
        trigger_type="periodic",
        policy_version_id=uuid4(),
        available_at=available_at or datetime.now(UTC),
        status=status,
    )
    session.add(job)
    await session.flush()
    return tenant, version, job


@pytest.mark.asyncio
async def test_due_rescan_has_one_versioned_outbox_and_only_one_worker_can_claim(session) -> None:
    _, _, job = await _rescan_job(session)
    now = datetime.now(UTC)
    service = ExperienceRescanService(session)

    assert await service.dispatch_due(now=now, limit=10) == (job.rescan_job_id,)
    assert await service.dispatch_due(now=now, limit=10) == ()
    lease = await service.claim(
        rescan_job_id=job.rescan_job_id,
        worker_id="worker-a",
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    assert lease is not None
    assert await service.claim(
        rescan_job_id=job.rescan_job_id,
        worker_id="worker-b",
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=1),
    ) is None
    events = tuple(await session.scalars(select(OutboxEvent)))
    assert len(events) == 1
    assert events[0].reference_id == job.rescan_job_id


@pytest.mark.asyncio
async def test_expired_running_rescan_is_requeued_with_new_outbox_version(session) -> None:
    _, _, job = await _rescan_job(session)
    now = datetime.now(UTC)
    service = ExperienceRescanService(session)
    lease = await service.claim(
        rescan_job_id=job.rescan_job_id,
        worker_id="crashed-worker",
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(seconds=1),
    )
    assert lease is not None
    assert await service.recover_expired(now=now + timedelta(seconds=2), limit=10) == (job.rescan_job_id,)
    current = await session.get(ExperienceRescanJob, job.rescan_job_id)
    assert current is not None
    assert current.status == "pending"
    assert current.error_code == "rescan_lease_expired"
    assert len(tuple(await session.scalars(select(OutboxEvent)))) == 1


@pytest.mark.asyncio
async def test_completion_persists_hash_only_assessment(session) -> None:
    _, _, job = await _rescan_job(session)
    now = datetime.now(UTC)
    service = ExperienceRescanService(session)
    lease = await service.claim(
        rescan_job_id=job.rescan_job_id,
        worker_id="worker-a",
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    assert lease is not None
    assert await service.complete(
        lease=lease,
        result=ExperienceRescanAssessmentResult(
            prior_policy_hash="c" * 64,
            new_policy_hash="d" * 64,
            risk_level=PrivacyRiskLevel.LOW,
            publishable=True,
            reason_codes=("periodic_scan_clear",),
        ),
        now=now,
    )
    assessments = tuple(await session.scalars(select(ExperienceRescanAssessment)))
    assert len(assessments) == 1
    assert assessments[0].reason_codes == ["periodic_scan_clear"]


@pytest.mark.asyncio
async def test_processor_failure_suspends_published_version_before_physical_cleanup(session) -> None:
    _, version, job = await _rescan_job(session)
    now = datetime.now(UTC)
    service = ExperienceRescanService(session)
    lease = await service.claim(
        rescan_job_id=job.rescan_job_id,
        worker_id="worker-a",
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    assert lease is not None
    assert await service.fail(lease=lease, error_code="detector_unavailable", now=now)
    state = await session.get(ExperienceVersionLifecycleState, version.version_id)
    current = await session.get(ExperienceRescanJob, job.rescan_job_id)
    assert current is not None
    await session.refresh(current)
    assert state is not None and state.lifecycle_status == "suspended"
    assert current.status == "failed"


@pytest.mark.asyncio
async def test_high_risk_completed_rescan_stops_retrieval_pending_new_review(session) -> None:
    _, version, job = await _rescan_job(session)
    now = datetime.now(UTC)
    service = ExperienceRescanService(session)
    lease = await service.claim(
        rescan_job_id=job.rescan_job_id,
        worker_id="worker-a",
        lease_token=uuid4(),
        now=now,
        lease_until=now + timedelta(minutes=1),
    )
    assert lease is not None
    assert await service.complete(
        lease=lease,
        result=ExperienceRescanAssessmentResult(
            prior_policy_hash="c" * 64,
            new_policy_hash="d" * 64,
            risk_level=PrivacyRiskLevel.HIGH,
            publishable=False,
            reason_codes=("linkage_risk",),
            requires_new_version=True,
        ),
        now=now,
    )
    state = await session.get(ExperienceVersionLifecycleState, version.version_id)
    assert state is not None and state.lifecycle_status == "suspended"
