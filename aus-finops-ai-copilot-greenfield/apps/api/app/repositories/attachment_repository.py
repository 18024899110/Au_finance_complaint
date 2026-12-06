"""Tenant-scoped attachment persistence operations."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.attachment import (
    AttachmentProcessingAttempt,
    AttachmentProcessingJob,
    AttachmentUploadReservation,
    CaseAttachment,
)
from apps.api.app.models.conversation import Case, OutboxEvent
from packages.schemas.attachment_types import ClaimedProcessingJob, ProcessingStage


@dataclass(frozen=True, slots=True)
class AttachmentBudgetSnapshot:
    attachment_count: int
    total_bytes: int
    total_pages: int


class CaseNotFound(LookupError):
    """The requested Case is not available inside the caller tenant."""


@dataclass(frozen=True, slots=True)
class ProcessingClaimRejected:
    processing_job_id: UUID
    reason: str


class AttachmentRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AttachmentBudgetSnapshot；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_case_attachment_budget(
        self, *, tenant_id: UUID, case_id: UUID
    ) -> AttachmentBudgetSnapshot:
        case = await self._session.scalar(
            select(Case)
            .where(Case.tenant_id == tenant_id, Case.case_id == case_id)
            .with_for_update()
        )
        if case is None:
            raise CaseNotFound("Case is not available in this tenant")
        rows = await self._session.execute(
            select(CaseAttachment)
            .where(
                CaseAttachment.tenant_id == tenant_id,
                CaseAttachment.case_id == case_id,
                CaseAttachment.lifecycle_status == "active",
            )
            .with_for_update()
        )
        attachments = rows.scalars().all()
        reservations = await self._session.scalars(
            select(AttachmentUploadReservation).where(
                AttachmentUploadReservation.tenant_id == tenant_id,
                AttachmentUploadReservation.case_id == case_id,
                AttachmentUploadReservation.status.in_(("reserved", "stored")),
            )
        )
        pending = tuple(reservations.all())
        return AttachmentBudgetSnapshot(
            attachment_count=len(attachments) + len(pending),
            total_bytes=sum(attachment.authoritative_bytes or 0 for attachment in attachments)
            + sum(reservation.reserved_bytes for reservation in pending),
            total_pages=sum(attachment.authoritative_page_count or 0 for attachment in attachments),
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id、attachment_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 AttachmentRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseAttachment | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_for_update(
        self, *, tenant_id: UUID, case_id: UUID, attachment_id: UUID
    ) -> CaseAttachment | None:
        return cast(
            CaseAttachment | None,
            await self._session.scalar(
                select(CaseAttachment)
                .where(
                    CaseAttachment.tenant_id == tenant_id,
                    CaseAttachment.case_id == case_id,
                    CaseAttachment.attachment_id == attachment_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：按范围列出目标记录，并遵守 AttachmentRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[CaseAttachment, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_active(self, *, tenant_id: UUID, case_id: UUID) -> tuple[CaseAttachment, ...]:
        rows = await self._session.scalars(
            select(CaseAttachment)
            .where(
                CaseAttachment.tenant_id == tenant_id,
                CaseAttachment.case_id == case_id,
                CaseAttachment.lifecycle_status == "active",
            )
            .order_by(CaseAttachment.created_at, CaseAttachment.attachment_id)
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、tenant_id、case_id、client_request_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 AttachmentRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseAttachment | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_by_client_request(
        self, *, tenant_id: UUID, case_id: UUID, client_request_id: str
    ) -> CaseAttachment | None:
        return cast(
            CaseAttachment | None,
            await self._session.scalar(
                select(CaseAttachment).where(
                    CaseAttachment.tenant_id == tenant_id,
                    CaseAttachment.case_id == case_id,
                    CaseAttachment.client_request_id == client_request_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id、client_request_id、lock。
    # 2. 逻辑：读取目标记录或配置，并遵守 AttachmentRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AttachmentUploadReservation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_reservation_by_client_request(
        self, *, tenant_id: UUID, case_id: UUID, client_request_id: str, lock: bool = False
    ) -> AttachmentUploadReservation | None:
        query = select(AttachmentUploadReservation).where(
            AttachmentUploadReservation.tenant_id == tenant_id,
            AttachmentUploadReservation.case_id == case_id,
            AttachmentUploadReservation.client_request_id == client_request_id,
        )
        if lock:
            query = query.with_for_update()
        return cast(AttachmentUploadReservation | None, await self._session.scalar(query))


class ProcessingJobRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、processing_job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedProcessingJob | ProcessingClaimRejected；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def claim(
        self,
        *,
        processing_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedProcessingJob | ProcessingClaimRejected:
        result = await self._session.execute(
            update(AttachmentProcessingJob)
            .where(
                AttachmentProcessingJob.processing_job_id == processing_job_id,
                AttachmentProcessingJob.cancel_requested.is_(False),
                AttachmentProcessingJob.status.in_(("pending", "retry_pending")),
                AttachmentProcessingJob.available_at <= now,
            )
            .values(
                status="processing",
                lease_owner=worker_id,
                lease_token=lease_token,
                lease_expires_at=lease_until,
                heartbeat_at=now,
                attempts=AttachmentProcessingJob.attempts + 1,
                version=AttachmentProcessingJob.version + 1,
            )
            .returning(AttachmentProcessingJob)
        )
        job = result.scalar_one_or_none()
        if job is None:
            return ProcessingClaimRejected(processing_job_id, "not_dispatchable")
        self._session.add(
            AttachmentProcessingAttempt(
                processing_job_id=job.processing_job_id,
                attempt_number=job.attempts,
                worker_id=worker_id,
                outcome="claimed",
            )
        )
        await self._session.flush()
        return _claimed_processing_job(job)

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、now、lease_until。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedProcessingJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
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
        result = await self._session.execute(
            update(AttachmentProcessingJob)
            .where(
                AttachmentProcessingJob.processing_job_id == processing_job_id,
                AttachmentProcessingJob.status == "processing",
                AttachmentProcessingJob.lease_owner == lease_owner,
                AttachmentProcessingJob.lease_token == lease_token,
                AttachmentProcessingJob.version == expected_version,
                AttachmentProcessingJob.lease_expires_at > now,
            )
            .values(
                heartbeat_at=now,
                lease_expires_at=lease_until,
                version=AttachmentProcessingJob.version + 1,
            )
            .returning(AttachmentProcessingJob)
        )
        job = result.scalar_one_or_none()
        return _claimed_processing_job(job) if job is not None else None

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def is_cancel_requested(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
    ) -> bool:
        value = await self._session.scalar(
            select(AttachmentProcessingJob.cancel_requested).where(
                AttachmentProcessingJob.processing_job_id == processing_job_id,
                AttachmentProcessingJob.status == "processing",
                AttachmentProcessingJob.lease_owner == lease_owner,
                AttachmentProcessingJob.lease_token == lease_token,
                AttachmentProcessingJob.version == expected_version,
            )
        )
        return True if value is None else bool(value)

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def complete(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
    ) -> bool:
        return await self._finish(
            processing_job_id=processing_job_id,
            lease_owner=lease_owner,
            lease_token=lease_token,
            expected_version=expected_version,
            now=now,
            status="completed",
            error_code=None,
        )

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def cancelled(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
    ) -> bool:
        return await self._finish(
            processing_job_id=processing_job_id,
            lease_owner=lease_owner,
            lease_token=lease_token,
            expected_version=expected_version,
            now=now,
            status="cancelled",
            error_code="cancelled",
        )

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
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
        return await self._finish(
            processing_job_id=processing_job_id,
            lease_owner=lease_owner,
            lease_token=lease_token,
            expected_version=expected_version,
            now=now,
            status="retry_pending",
            error_code=error_code,
        )

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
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
        return await self._finish(
            processing_job_id=processing_job_id,
            lease_owner=lease_owner,
            lease_token=lease_token,
            expected_version=expected_version,
            now=now,
            status="failed",
            error_code=error_code,
        )

    # 1. 输入：调用方传入的 self、now、batch_size。
    # 2. 逻辑：按范围列出目标记录，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_expired_retryable(
        self, *, now: datetime, batch_size: int
    ) -> tuple[UUID, ...]:
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        result = await self._session.scalars(
            select(AttachmentProcessingJob.processing_job_id)
            .where(
                AttachmentProcessingJob.status == "processing",
                AttachmentProcessingJob.cancel_requested.is_(False),
                AttachmentProcessingJob.lease_expires_at <= now,
            )
            .order_by(AttachmentProcessingJob.lease_expires_at, AttachmentProcessingJob.processing_job_id)
            .limit(batch_size)
        )
        return tuple(result.all())

    # 1. 输入：调用方传入的 self、processing_job_id、worker_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def recover_expired(
        self, *, processing_job_id: UUID, worker_id: str, now: datetime
    ) -> bool:
        result = await self._session.execute(
            update(AttachmentProcessingJob)
            .where(
                AttachmentProcessingJob.processing_job_id == processing_job_id,
                AttachmentProcessingJob.status == "processing",
                AttachmentProcessingJob.cancel_requested.is_(False),
                AttachmentProcessingJob.lease_expires_at <= now,
            )
            .values(
                status="retry_pending",
                available_at=now,
                error_code="worker_lease_expired",
                lease_owner=None,
                lease_token=None,
                lease_expires_at=None,
                heartbeat_at=None,
                version=AttachmentProcessingJob.version + 1,
            )
            .returning(
                AttachmentProcessingJob.tenant_id,
                AttachmentProcessingJob.version,
            )
        )
        recovered = result.one_or_none()
        if recovered is None:
            return False
        tenant_id, version = recovered
        self._session.add(
            OutboxEvent(
                tenant_id=tenant_id,
                event_type="attachment.processing.retry.requested",
                reference_type="attachment_processing_job",
                reference_id=processing_job_id,
                routing_key="attachment_processing",
                idempotency_key=f"attachment.processing.retry.requested:{processing_job_id}:{version}",
            )
        )
        await self._session.flush()
        return True

    # 1. 输入：调用方传入的 self、processing_job_id、lease_owner、lease_token、expected_version、now、status、error_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ProcessingJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _finish(
        self,
        *,
        processing_job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
        status: str,
        error_code: str | None,
    ) -> bool:
        result = cast(
            CursorResult[Any],
            await self._session.execute(
                update(AttachmentProcessingJob)
                .execution_options(synchronize_session=False)
                .where(
                    AttachmentProcessingJob.processing_job_id == processing_job_id,
                    AttachmentProcessingJob.status == "processing",
                    AttachmentProcessingJob.lease_owner == lease_owner,
                    AttachmentProcessingJob.lease_token == lease_token,
                    AttachmentProcessingJob.version == expected_version,
                    AttachmentProcessingJob.lease_expires_at > now,
                )
                .values(
                    status=status,
                    error_code=error_code,
                    lease_owner=None,
                    lease_token=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                    version=AttachmentProcessingJob.version + 1,
                )
            ),
        )
        return bool(result.rowcount)


# 1. 输入：调用方传入的 job。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ClaimedProcessingJob；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _claimed_processing_job(job: AttachmentProcessingJob) -> ClaimedProcessingJob:
    if job.lease_owner is None or job.lease_token is None or job.lease_expires_at is None:
        raise RuntimeError("Claimed processing job is missing lease data")
    return ClaimedProcessingJob(
        processing_job_id=job.processing_job_id,
        tenant_id=job.tenant_id,
        case_id=job.case_id,
        attachment_id=job.attachment_id,
        source_version_id=job.source_version_id,
        current_stage=ProcessingStage(job.current_stage),
        lease_owner=job.lease_owner,
        lease_token=job.lease_token,
        lease_expires_at=job.lease_expires_at,
        version=job.version,
    )
