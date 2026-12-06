"""Reliable, idempotent scheduling of delayed historical-experience candidates."""

from __future__ import annotations

import hashlib
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.historical_experience.eligibility import evaluate_experience_eligibility
from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.historical_experience import ExperienceCandidateJob
from apps.api.app.repositories.historical_experience_repository import (
    HistoricalExperienceRepository,
)
from packages.schemas.experience import (
    CaseEligibilitySnapshot,
    ExperienceCandidateJobRef,
    TenantExperienceFeatureConfigRef,
)


class CandidateScheduleRequest(BaseModel):
    """Trusted server-side closure input; no raw Case text or attachment content is allowed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_snapshot: CaseEligibilitySnapshot
    feature_config: TenantExperienceFeatureConfigRef
    source_case_relation_ref: str = Field(min_length=32, max_length=128)
    available_at: datetime


class CandidateSchedulingRejected(ValueError):
    pass


class ExperienceCandidateService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceCandidateService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = HistoricalExperienceRepository(session)

    # 1. 输入：调用方传入的 self、request、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceCandidateService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceCandidateJobRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def schedule(self, *, request: CandidateScheduleRequest, now: datetime) -> ExperienceCandidateJobRef:
        decision = evaluate_experience_eligibility(
            case_snapshot=request.case_snapshot, feature_config=request.feature_config, now=now
        )
        if not decision.eligible:
            raise CandidateSchedulingRejected(",".join(decision.reason_codes))
        if request.available_at < now:
            raise CandidateSchedulingRejected("cooling_off_time_not_in_future_or_current")
        key = _candidate_key(
            tenant_id=request.case_snapshot.tenant_id,
            source_case_id=request.case_snapshot.case_id,
            source_case_relation_ref=request.source_case_relation_ref,
            case_version=request.case_snapshot.case_version,
            config_version_id=request.feature_config.config_version_id,
        )
        existing = await self._repository.candidate_by_idempotency_key(
            tenant_id=request.case_snapshot.tenant_id, idempotency_key=key
        )
        if existing is not None:
            return _ref(existing)
        candidate = ExperienceCandidateJob(
            tenant_id=request.case_snapshot.tenant_id,
            source_case_id=request.case_snapshot.case_id,
            source_case_relation_ref=request.source_case_relation_ref,
            source_case_version=request.case_snapshot.case_version,
            available_at=request.available_at,
            status="pending",
            config_version_id=request.feature_config.config_version_id,
            idempotency_key=key,
        )
        self._session.add(candidate)
        await self._session.flush()
        outbox = OutboxEvent(
            tenant_id=request.case_snapshot.tenant_id,
            event_type="experience.candidate.requested",
            reference_type="experience_candidate_job",
            reference_id=candidate.job_id,
            routing_key="experience_candidate",
            idempotency_key=f"experience.candidate.requested:{candidate.job_id}",
            available_at=request.available_at,
        )
        self._session.add(outbox)
        await self._session.flush()
        return _ref(candidate)


# 1. 输入：调用方传入的 tenant_id、source_case_id、source_case_relation_ref、case_version、config_version_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _candidate_key(
    *,
    tenant_id: UUID,
    source_case_id: UUID,
    source_case_relation_ref: str,
    case_version: int,
    config_version_id: UUID,
) -> str:
    value = f"{tenant_id}:{source_case_id}:{source_case_relation_ref}:{case_version}:{config_version_id}"
    return hashlib.sha256(value.encode()).hexdigest()


# 1. 输入：调用方传入的 candidate。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceCandidateJobRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _ref(candidate: ExperienceCandidateJob) -> ExperienceCandidateJobRef:
    return ExperienceCandidateJobRef(
        job_id=candidate.job_id,
        tenant_id=candidate.tenant_id,
        case_id=_required_source_case_id(candidate),
        case_version=candidate.source_case_version,
        available_at=candidate.available_at,
        status=candidate.status,
        config_version_id=candidate.config_version_id,
    )


# 1. 输入：调用方传入的 candidate。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _required_source_case_id(candidate: ExperienceCandidateJob) -> UUID:
    if candidate.source_case_id is None:
        raise CandidateSchedulingRejected("candidate_source_case_missing")
    return candidate.source_case_id
