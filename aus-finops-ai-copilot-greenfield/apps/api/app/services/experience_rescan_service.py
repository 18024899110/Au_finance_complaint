"""Durable scheduling and lease-bound state transitions for privacy rescans.

The service stores only operational references and scanner hashes.  A failed or overdue rescan is
intentionally visible to retrieval as a hard stop; stale Milvus rows therefore cannot become
eligible while the physical delete or a later governed review is pending.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.experience_operations import (
    ExperienceRescanAssessment,
    ExperienceRescanJob,
)
from apps.api.app.services.experience_lifecycle_service import ExperienceLifecycleService
from packages.schemas.experience import (
    ClaimedExperienceRescanJob,
    ExperienceRescanAssessmentResult,
    PrivacyRiskLevel,
)
from packages.schemas.ownership_types import KnowledgeScopeKind


class ExperienceRescanConflict(RuntimeError):
    """A rescan transition lost its lease or no longer matches durable state."""


class ExperienceRescanService:
    """PostgreSQL authority for scheduling, leasing, and completing one rescan job."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRescanService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、now、limit。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRescanService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def dispatch_due(self, *, now: datetime, limit: int) -> tuple[UUID, ...]:
        """Create one versioned Outbox event for each due pending job."""
        if limit <= 0:
            raise ValueError("rescan dispatch limit must be positive")
        async with self._transaction():
            jobs = await self._session.scalars(
                select(ExperienceRescanJob)
                .where(
                    ExperienceRescanJob.status == "pending",
                    ExperienceRescanJob.available_at <= now,
                )
                .order_by(ExperienceRescanJob.available_at, ExperienceRescanJob.rescan_job_id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
            dispatched: list[UUID] = []
            for job in jobs:
                if await self._ensure_outbox(job=job, now=now):
                    dispatched.append(job.rescan_job_id)
            return tuple(dispatched)

    # 1. 输入：调用方传入的 self、now、limit。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRescanService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def recover_expired(self, *, now: datetime, limit: int) -> tuple[UUID, ...]:
        """Return expired running jobs to pending and publish a new durable dispatch event."""
        if limit <= 0:
            raise ValueError("rescan recovery limit must be positive")
        async with self._transaction():
            jobs = await self._session.scalars(
                select(ExperienceRescanJob)
                .where(
                    ExperienceRescanJob.status == "running",
                    ExperienceRescanJob.lease_expires_at.is_not(None),
                    ExperienceRescanJob.lease_expires_at <= now,
                )
                .order_by(ExperienceRescanJob.lease_expires_at, ExperienceRescanJob.rescan_job_id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
            recovered: list[UUID] = []
            for job in jobs:
                job.status = "pending"
                job.lease_owner = None
                job.lease_token = None
                job.lease_expires_at = None
                job.heartbeat_at = None
                job.available_at = now
                job.error_code = "rescan_lease_expired"
                job.version += 1
                await self._session.flush()
                await self._ensure_outbox(job=job, now=now)
                recovered.append(job.rescan_job_id)
            return tuple(recovered)

    # 1. 输入：调用方传入的 self、rescan_job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 ExperienceRescanService 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedExperienceRescanJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def claim(
        self,
        *,
        rescan_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedExperienceRescanJob | None:
        result = await self._session.execute(
            update(ExperienceRescanJob)
            .where(
                ExperienceRescanJob.rescan_job_id == rescan_job_id,
                ExperienceRescanJob.status == "pending",
                ExperienceRescanJob.available_at <= now,
            )
            .values(
                status="running",
                lease_owner=worker_id,
                lease_token=lease_token,
                lease_expires_at=lease_until,
                heartbeat_at=now,
                attempts=ExperienceRescanJob.attempts + 1,
                version=ExperienceRescanJob.version + 1,
            )
            .returning(ExperienceRescanJob)
        )
        job = result.scalar_one_or_none()
        return _claimed(job) if isinstance(job, ExperienceRescanJob) else None

    # 1. 输入：调用方传入的 self、lease、now、lease_until。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRescanService 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedExperienceRescanJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def heartbeat(
        self,
        *,
        lease: ClaimedExperienceRescanJob,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedExperienceRescanJob | None:
        result = await self._session.execute(
            update(ExperienceRescanJob)
            .where(
                ExperienceRescanJob.rescan_job_id == lease.rescan_job_id,
                ExperienceRescanJob.status == "running",
                ExperienceRescanJob.lease_owner == lease.lease_owner,
                ExperienceRescanJob.lease_token == lease.lease_token,
                ExperienceRescanJob.version == lease.version,
                ExperienceRescanJob.lease_expires_at > now,
            )
            .values(
                heartbeat_at=now,
                lease_expires_at=lease_until,
                version=ExperienceRescanJob.version + 1,
            )
            .returning(ExperienceRescanJob)
        )
        job = result.scalar_one_or_none()
        return _claimed(job) if isinstance(job, ExperienceRescanJob) else None

    # 1. 输入：调用方传入的 self、lease、result、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRescanService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def complete(
        self,
        *,
        lease: ClaimedExperienceRescanJob,
        result: ExperienceRescanAssessmentResult,
        now: datetime,
    ) -> bool:
        async with self._transaction():
            updated = await self._finish(
                lease=lease, status="completed", error_code=None, now=now
            )
            if not updated:
                return False
            self._session.add(
                ExperienceRescanAssessment(
                    tenant_id=lease.tenant_id,
                    rescan_job_id=lease.rescan_job_id,
                    prior_policy_hash=result.prior_policy_hash,
                    new_policy_hash=result.new_policy_hash,
                    risk_level=result.risk_level.value,
                    publishable=result.publishable,
                    reason_codes=list(result.reason_codes),
                )
            )
            if (
                result.risk_level in {PrivacyRiskLevel.HIGH, PrivacyRiskLevel.CRITICAL}
                or not result.publishable
                or result.requires_new_version
            ):
                await ExperienceLifecycleService(self._session).suspend_for_rescan_failure(
                    tenant_id=lease.tenant_id,
                    version_id=lease.version_id,
                    reason_code="privacy_rescan_requires_review",
                    operation_id=uuid4(),
                )
            return True

    # 1. 输入：调用方传入的 self、lease、error_code、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRescanService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def fail(
        self,
        *,
        lease: ClaimedExperienceRescanJob,
        error_code: str,
        now: datetime,
    ) -> bool:
        if not error_code.strip():
            raise ValueError("rescan error_code is required")
        async with self._transaction():
            failed = await self._finish(lease=lease, status="failed", error_code=error_code, now=now)
            if failed:
                await ExperienceLifecycleService(self._session).suspend_for_rescan_failure(
                    tenant_id=lease.tenant_id,
                    version_id=lease.version_id,
                    reason_code="privacy_rescan_failed",
                    operation_id=uuid4(),
                )
            return failed

    # 1. 输入：调用方传入的 self、lease、status、error_code、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRescanService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _finish(
        self,
        *,
        lease: ClaimedExperienceRescanJob,
        status: str,
        error_code: str | None,
        now: datetime,
    ) -> bool:
        result = cast(
            CursorResult[object],
            await self._session.execute(
                update(ExperienceRescanJob)
                .where(
                    ExperienceRescanJob.rescan_job_id == lease.rescan_job_id,
                    ExperienceRescanJob.status == "running",
                    ExperienceRescanJob.lease_owner == lease.lease_owner,
                    ExperienceRescanJob.lease_token == lease.lease_token,
                    ExperienceRescanJob.version == lease.version,
                    ExperienceRescanJob.lease_expires_at > now,
                )
                .execution_options(synchronize_session=False)
                .values(
                    status=status,
                    error_code=error_code,
                    lease_owner=None,
                    lease_token=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                    version=ExperienceRescanJob.version + 1,
                    updated_at=now,
                )
            ),
        )
        return result.rowcount == 1

    # 1. 输入：调用方传入的 self、job、now。
    # 2. 逻辑：校验并确保必要条件成立，并遵守 ExperienceRescanService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _ensure_outbox(self, *, job: ExperienceRescanJob, now: datetime) -> bool:
        key = _outbox_key(job)
        existing = await self._session.scalar(
            select(OutboxEvent.outbox_event_id).where(OutboxEvent.idempotency_key == key)
        )
        if existing is not None:
            return False
        self._session.add(
            OutboxEvent(
                scope_kind=KnowledgeScopeKind.TENANT.value,
                tenant_id=job.tenant_id,
                event_type="experience.rescan.requested",
                reference_type="experience_rescan_job",
                reference_id=job.rescan_job_id,
                routing_key="experience_rescan",
                idempotency_key=key,
                available_at=now,
            )
        )
        return True

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRescanService 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[None]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[None]:
        if self._session.in_transaction():
            async with self._session.begin_nested():
                yield
            return
        async with self._session.begin():
            yield


# 1. 输入：调用方传入的 job。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _outbox_key(job: ExperienceRescanJob) -> str:
    return f"experience.rescan.requested:{job.rescan_job_id}:{job.version}"


# 1. 输入：调用方传入的 job。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ClaimedExperienceRescanJob；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _claimed(job: ExperienceRescanJob) -> ClaimedExperienceRescanJob:
    if (
        job.lease_owner is None
        or job.lease_token is None
        or job.lease_expires_at is None
    ):
        raise ExperienceRescanConflict("claimed_rescan_lease_missing")
    return ClaimedExperienceRescanJob(
        rescan_job_id=job.rescan_job_id,
        tenant_id=job.tenant_id,
        version_id=job.version_id,
        policy_version_id=job.policy_version_id,
        trigger_type=job.trigger_type,
        lease_owner=job.lease_owner,
        lease_token=job.lease_token,
        lease_expires_at=job.lease_expires_at,
        attempt_no=job.attempts,
        version=job.version,
    )
