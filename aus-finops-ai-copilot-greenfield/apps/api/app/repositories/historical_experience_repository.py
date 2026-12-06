"""Tenant-scoped persistence primitives for HistoricalCaseExperienceService."""

from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.historical_experience import (
    ExperienceCandidateJob,
    ExperienceSourceSnapshot,
)


class HistoricalExperienceRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HistoricalExperienceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、idempotency_key。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HistoricalExperienceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceCandidateJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def candidate_by_idempotency_key(
        self, *, tenant_id: UUID, idempotency_key: str
    ) -> ExperienceCandidateJob | None:
        return cast(ExperienceCandidateJob | None, await self._session.scalar(
            select(ExperienceCandidateJob)
            .where(
                ExperienceCandidateJob.tenant_id == tenant_id,
                ExperienceCandidateJob.idempotency_key == idempotency_key,
            )
            .with_for_update()
        ))

    # 1. 输入：调用方传入的 self、tenant_id、snapshot_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HistoricalExperienceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceSourceSnapshot | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def snapshot_by_hash(
        self, *, tenant_id: UUID, snapshot_hash: str
    ) -> ExperienceSourceSnapshot | None:
        return cast(ExperienceSourceSnapshot | None, await self._session.scalar(
            select(ExperienceSourceSnapshot)
            .where(
                ExperienceSourceSnapshot.tenant_id == tenant_id,
                ExperienceSourceSnapshot.snapshot_hash == snapshot_hash,
            )
            .with_for_update()
        ))

    # 1. 输入：调用方传入的 self、candidate、outbox。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 HistoricalExperienceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_candidate(self, candidate: ExperienceCandidateJob, outbox: OutboxEvent) -> None:
        self._session.add_all((candidate, outbox))

    # 1. 输入：调用方传入的 self、snapshot。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 HistoricalExperienceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_snapshot(self, snapshot: ExperienceSourceSnapshot) -> None:
        self._session.add(snapshot)

    # 1. 输入：调用方传入的 self、tenant_id、job_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HistoricalExperienceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceCandidateJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_dispatchable_candidate(
        self, *, tenant_id: UUID, job_id: UUID, now: datetime
    ) -> ExperienceCandidateJob | None:
        return cast(ExperienceCandidateJob | None, await self._session.scalar(
            select(ExperienceCandidateJob)
            .where(
                ExperienceCandidateJob.tenant_id == tenant_id,
                ExperienceCandidateJob.job_id == job_id,
                ExperienceCandidateJob.status.in_(("pending", "retry_pending")),
                ExperienceCandidateJob.available_at <= now,
            )
            .with_for_update()
        ))
