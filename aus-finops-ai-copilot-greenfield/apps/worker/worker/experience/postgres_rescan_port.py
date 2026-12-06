"""Short-transaction PostgreSQL adapter for the experience rescan worker."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.app.services.experience_rescan_service import ExperienceRescanService
from packages.schemas.experience import ClaimedExperienceRescanJob, ExperienceRescanAssessmentResult


class PostgresExperienceRescanPort:
    """Every worker action obtains its own transaction and CAS is enforced in PostgreSQL."""

    # 1. 输入：调用方传入的 self、session_factory。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresExperienceRescanPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    # 1. 输入：调用方传入的 self、now、limit。
    # 2. 逻辑：投递已持久化的任务引用，并遵守 PostgresExperienceRescanPort 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def dispatch_due(self, *, now: datetime, limit: int) -> tuple[UUID, ...]:
        async with self._sessions() as session:
            return await ExperienceRescanService(session).dispatch_due(now=now, limit=limit)

    # 1. 输入：调用方传入的 self、now、limit。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresExperienceRescanPort 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def recover_expired(self, *, now: datetime, limit: int) -> tuple[UUID, ...]:
        async with self._sessions() as session:
            return await ExperienceRescanService(session).recover_expired(now=now, limit=limit)

    # 1. 输入：调用方传入的 self、rescan_job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 PostgresExperienceRescanPort 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedExperienceRescanJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def claim(
        self,
        *,
        rescan_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedExperienceRescanJob | None:
        async with self._sessions() as session, session.begin():
            return await ExperienceRescanService(session).claim(
                rescan_job_id=rescan_job_id,
                worker_id=worker_id,
                lease_token=lease_token,
                now=now,
                lease_until=lease_until,
            )

    # 1. 输入：调用方传入的 self、lease、now、lease_until。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresExperienceRescanPort 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedExperienceRescanJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def heartbeat(
        self, *, lease: ClaimedExperienceRescanJob, now: datetime, lease_until: datetime
    ) -> ClaimedExperienceRescanJob | None:
        async with self._sessions() as session, session.begin():
            return await ExperienceRescanService(session).heartbeat(
                lease=lease, now=now, lease_until=lease_until
            )

    # 1. 输入：调用方传入的 self、lease、result、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresExperienceRescanPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete(
        self,
        *,
        lease: ClaimedExperienceRescanJob,
        result: ExperienceRescanAssessmentResult,
        now: datetime,
    ) -> bool:
        async with self._sessions() as session:
            return await ExperienceRescanService(session).complete(lease=lease, result=result, now=now)

    # 1. 输入：调用方传入的 self、lease、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresExperienceRescanPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def fail(self, *, lease: ClaimedExperienceRescanJob, error_code: str, now: datetime) -> bool:
        async with self._sessions() as session:
            return await ExperienceRescanService(session).fail(
                lease=lease, error_code=error_code, now=now
            )
