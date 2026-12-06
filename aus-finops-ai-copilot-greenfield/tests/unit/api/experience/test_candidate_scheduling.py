from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.historical_experience import ExperienceCandidateJob
from apps.api.app.models.security import Tenant
from apps.api.app.services.experience_candidate_service import (
    CandidateScheduleRequest,
    CandidateSchedulingRejected,
    ExperienceCandidateService,
)
from packages.schemas.experience import CaseEligibilitySnapshot, TenantExperienceFeatureConfigRef


def _case(tenant_id):
    return CaseEligibilitySnapshot(
        tenant_id=tenant_id,
        case_id=uuid4(),
        case_version=2,
        case_status="closed",
        final_outcome_code="resolved",
        approved_draft_version_id=uuid4(),
        approved_draft_content_hash="a" * 64,
        compliance_evaluation_id=uuid4(),
        compliance_passed=True,
        approval_current=True,
        has_reopen_or_appeal=False,
        has_reinvestigation=False,
        has_legal_hold=False,
        is_quarantined=False,
        is_excluded=False,
    )


def _config(tenant_id):
    return TenantExperienceFeatureConfigRef(
        tenant_id=tenant_id,
        config_version_id=uuid4(),
        enabled=True,
        kill_switch_active=False,
        cooling_off_policy_id=uuid4(),
    )


@pytest.mark.asyncio
async def test_candidate_schedule_is_idempotent_and_writes_outbox(session) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    now = datetime.now(UTC)
    request = CandidateScheduleRequest(
        case_snapshot=_case(tenant.tenant_id),
        feature_config=_config(tenant.tenant_id),
        source_case_relation_ref="a" * 64,
        available_at=now + timedelta(days=1),
    )
    service = ExperienceCandidateService(session)
    first = await service.schedule(request=request, now=now)
    duplicate = await service.schedule(request=request, now=now)

    assert duplicate.job_id == first.job_id
    jobs = (await session.scalars(select(ExperienceCandidateJob))).all()
    events = (await session.scalars(select(OutboxEvent))).all()
    assert len(jobs) == len(events) == 1
    assert jobs[0].source_case_id == request.case_snapshot.case_id
    assert events[0].reference_id == first.job_id


@pytest.mark.asyncio
async def test_ineligible_case_does_not_create_candidate_or_outbox(session) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    now = datetime.now(UTC)
    case = _case(tenant.tenant_id).model_copy(update={"case_status": "active"})
    with pytest.raises(CandidateSchedulingRejected, match="case_not_formally_closed"):
        await ExperienceCandidateService(session).schedule(
            request=CandidateScheduleRequest(
                case_snapshot=case,
                feature_config=_config(tenant.tenant_id),
                source_case_relation_ref="a" * 64,
                available_at=now,
            ),
            now=now,
        )
    assert (await session.scalars(select(ExperienceCandidateJob))).all() == []
    assert (await session.scalars(select(OutboxEvent))).all() == []
