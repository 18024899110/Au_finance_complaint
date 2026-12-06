"""Short-transaction Worker adapter for the API-owned processing repository."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.app.repositories.attachment_repository import (
    ProcessingClaimRejected,
    ProcessingJobRepository,
)
from packages.schemas.attachment_types import ClaimedProcessingJob


class PostgresProcessingJobPort:
    # 1. 输入：调用方传入的 self、session_factory。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresProcessingJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    # 1. 输入：调用方传入的 self、processing_job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 PostgresProcessingJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedProcessingJob | ProcessingClaimRejected；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def claim(
        self,
        *,
        processing_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedProcessingJob | ProcessingClaimRejected:
        async with self._sessions() as session, session.begin():
            return await ProcessingJobRepository(session).claim(
                processing_job_id=processing_job_id,
                worker_id=worker_id,
                lease_token=lease_token,
                now=now,
                lease_until=lease_until,
            )

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、now、lease_until。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresProcessingJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedProcessingJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def heartbeat(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedProcessingJob | None:
        async with self._sessions() as session, session.begin():
            return await ProcessingJobRepository(session).heartbeat(
                processing_job_id=processing_job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
                now=now,
                lease_until=lease_until,
            )

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 PostgresProcessingJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def is_cancel_requested(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
    ) -> bool:
        async with self._sessions() as session:
            return await ProcessingJobRepository(session).is_cancel_requested(
                processing_job_id=processing_job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
            )

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresProcessingJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
    ) -> bool:
        async with self._sessions() as session, session.begin():
            return await ProcessingJobRepository(session).complete(
                processing_job_id=processing_job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
                now=now,
            )

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresProcessingJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def cancelled(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
    ) -> bool:
        async with self._sessions() as session, session.begin():
            return await ProcessingJobRepository(session).cancelled(
                processing_job_id=processing_job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
                now=now,
            )

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresProcessingJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def retry_pending(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool:
        async with self._sessions() as session, session.begin():
            return await ProcessingJobRepository(session).retry_pending(
                processing_job_id=processing_job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
                error_code=error_code,
                now=now,
            )

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresProcessingJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def fail(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool:
        async with self._sessions() as session, session.begin():
            return await ProcessingJobRepository(session).fail(
                processing_job_id=processing_job_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                expected_version=expected_version,
                error_code=error_code,
                now=now,
            )

    # 1. 输入：调用方传入的 self、now、batch_size。
    # 2. 逻辑：按范围列出目标记录，并遵守 PostgresProcessingJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def list_expired_retryable(self, *, now: datetime, batch_size: int) -> tuple[UUID, ...]:
        async with self._sessions() as session:
            return await ProcessingJobRepository(session).list_expired_retryable(
                now=now, batch_size=batch_size
            )

    # 1. 输入：调用方传入的 self、processing_job_id、worker_id、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresProcessingJobPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def recover_expired(self, *, processing_job_id: UUID, worker_id: str, now: datetime) -> bool:
        async with self._sessions() as session, session.begin():
            return await ProcessingJobRepository(session).recover_expired(
                processing_job_id=processing_job_id,
                worker_id=worker_id,
                now=now,
            )
