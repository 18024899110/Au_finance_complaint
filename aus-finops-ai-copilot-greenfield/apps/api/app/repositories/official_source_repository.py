"""Metadata-only official-source persistence and durable sync-job leasing."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import String, cast, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotLifecycleState,
    OfficialSourceAllowlist,
    OfficialSourceAllowlistVersion,
    OfficialSourceConditionalValidator,
    OfficialSourceSyncAttempt,
    OfficialSourceSyncJob,
    OfficialSyncReceipt,
)
from packages.policy_sources.contracts import ApprovedOfficialSource, ProtectedConditionalEtag
from packages.schemas.policy_types import ClaimedOfficialSyncJob, SyncClaimRejected


class OfficialSourceRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedOfficialSyncJob | SyncClaimRejected；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def claim_sync_job(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedOfficialSyncJob | SyncClaimRejected:
        result = await self._session.execute(
            update(OfficialSourceSyncJob)
            .execution_options(synchronize_session=False)
            .where(
                OfficialSourceSyncJob.sync_job_id == sync_job_id,
                OfficialSourceSyncJob.status.in_(("pending", "retry_pending")),
                OfficialSourceSyncJob.cancel_requested.is_(False),
                OfficialSourceSyncJob.available_at <= now,
                _source_is_active_and_current(),
            )
            .values(
                status="processing",
                lease_owner=worker_id,
                lease_token=lease_token,
                lease_expires_at=lease_until,
                heartbeat_at=now,
                attempts=OfficialSourceSyncJob.attempts + 1,
                version=OfficialSourceSyncJob.version + 1,
            )
            .returning(OfficialSourceSyncJob)
        )
        job = result.scalar_one_or_none()
        if job is not None:
            await self._session.refresh(job)
            self._session.add(
                OfficialSourceSyncAttempt(
                    sync_job_id=job.sync_job_id,
                    attempt_number=job.attempts,
                    worker_id=worker_id,
                    outcome="claimed",
                )
            )
            await self._session.flush()
            return _claimed(job)
        return await self._claim_rejection(sync_job_id=sync_job_id)

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、lease_token、expected_version、now、lease_until。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedOfficialSyncJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def heartbeat_sync_job(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedOfficialSyncJob | None:
        result = await self._session.execute(
            update(OfficialSourceSyncJob)
            .execution_options(synchronize_session=False)
            .where(
                OfficialSourceSyncJob.sync_job_id == sync_job_id,
                OfficialSourceSyncJob.status == "processing",
                OfficialSourceSyncJob.lease_owner == worker_id,
                OfficialSourceSyncJob.lease_token == lease_token,
                OfficialSourceSyncJob.version == expected_version,
                OfficialSourceSyncJob.lease_expires_at > now,
            )
            .values(
                heartbeat_at=now,
                lease_expires_at=lease_until,
                version=OfficialSourceSyncJob.version + 1,
            )
            .returning(OfficialSourceSyncJob)
        )
        job = result.scalar_one_or_none()
        if job is None:
            return None
        await self._session.refresh(job)
        return _claimed(job)

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、lease_token、expected_version、now、result_kind、response_metadata、content_hash、protected_etag、last_modified。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncReceipt | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def complete_sync_job(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
        result_kind: Literal["not_modified", "fetched"],
        response_metadata: Mapping[str, object],
        content_hash: str | None,
        protected_etag: ProtectedConditionalEtag | None = None,
        last_modified: datetime | None = None,
    ) -> OfficialSyncReceipt | None:
        metadata = _safe_response_metadata(response_metadata)
        _validate_receipt_result(
            result_kind=result_kind,
            response_metadata=metadata,
            content_hash=content_hash,
        )
        _validate_protected_etag(metadata=metadata, protected_etag=protected_etag)
        existing = await self._session.scalar(
            select(OfficialSyncReceipt).where(
                OfficialSyncReceipt.sync_job_id == sync_job_id,
                OfficialSyncReceipt.attempt_number
                == select(OfficialSourceSyncJob.attempts)
                .where(OfficialSourceSyncJob.sync_job_id == sync_job_id)
                .scalar_subquery(),
            )
        )
        if existing is not None:
            return existing
        job = await self._finish_sync_job(
            sync_job_id=sync_job_id,
            worker_id=worker_id,
            lease_token=lease_token,
            expected_version=expected_version,
            status="completed",
            error_code=None,
            available_at=None,
            now=now,
        )
        if job is None:
            return None
        receipt = OfficialSyncReceipt(
            sync_job_id=job.sync_job_id,
            attempt_number=job.attempts,
            source_id=job.source_id,
            source_config_version=job.source_config_version,
            requested_at=now,
            final_canonical_url=None,
            response_metadata=metadata,
            content_hash=content_hash,
            result_kind=result_kind,
            safety_manifest_ref=None,
        )
        self._session.add_all(
            (
                receipt,
                OfficialSourceSyncAttempt(
                    sync_job_id=job.sync_job_id,
                    attempt_number=job.attempts,
                    worker_id=worker_id,
                    outcome="completed",
                ),
            )
        )
        await self._upsert_conditional_validator(
            source_id=job.source_id,
            source_config_version=job.source_config_version,
            result_kind=result_kind,
            protected_etag=protected_etag,
            last_modified=last_modified,
        )
        await self._session.flush()
        return receipt

    # 1. 输入：调用方传入的 self、source_id、source_config_version。
    # 2. 逻辑：加载持久化或外部数据，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceConditionalValidator | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def load_conditional_validator(
        self, *, source_id: UUID, source_config_version: str
    ) -> OfficialSourceConditionalValidator | None:
        value = await self._session.scalar(
            select(OfficialSourceConditionalValidator).where(
                OfficialSourceConditionalValidator.source_id == source_id,
                OfficialSourceConditionalValidator.source_config_version == source_config_version,
            )
        )
        return value if isinstance(value, OfficialSourceConditionalValidator) else None

    # 1. 输入：调用方传入的 self、source_id、source_config_version。
    # 2. 逻辑：加载持久化或外部数据，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ApprovedOfficialSource | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def load_approved_source(
        self, *, source_id: UUID, source_config_version: str
    ) -> ApprovedOfficialSource | None:
        version = await self._session.scalar(
            select(OfficialSourceAllowlistVersion)
            .join(
                OfficialSourceAllowlist,
                OfficialSourceAllowlist.current_allowlist_version_id
                == OfficialSourceAllowlistVersion.allowlist_version_id,
            )
            .where(
                OfficialSourceAllowlist.source_id == source_id,
                OfficialSourceAllowlist.lifecycle_status == "active",
                _configuration_version_matches(source_config_version),
            )
        )
        if not isinstance(version, OfficialSourceAllowlistVersion) or version.entrypoint_url is None:
            return None
        return ApprovedOfficialSource(
            source_id=source_id,
            config_version=source_config_version,
            https_origin=version.https_origin,
            path_prefixes=tuple(version.allowed_path_prefixes),
            entrypoint_url=version.entrypoint_url,
            expected_content_types=tuple(version.expected_content_types),
        )

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、lease_token、expected_version。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def is_cancel_requested(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        expected_version: int,
    ) -> bool:
        value = await self._session.scalar(
            select(OfficialSourceSyncJob.cancel_requested).where(
                OfficialSourceSyncJob.sync_job_id == sync_job_id,
                OfficialSourceSyncJob.status == "processing",
                OfficialSourceSyncJob.lease_owner == worker_id,
                OfficialSourceSyncJob.lease_token == lease_token,
                OfficialSourceSyncJob.version == expected_version,
            )
        )
        return True if value is None else bool(value)

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、lease_token、expected_version、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceSyncJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def cancelled_sync_job(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
    ) -> OfficialSourceSyncJob | None:
        job = await self._finish_sync_job(
            sync_job_id=sync_job_id,
            worker_id=worker_id,
            lease_token=lease_token,
            expected_version=expected_version,
            status="cancelled",
            error_code="cancelled",
            available_at=None,
            now=now,
        )
        return self._append_attempt(job=job, worker_id=worker_id, outcome="cancelled", error_code="cancelled")

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、lease_token、expected_version、error_code、available_at、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceSyncJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def retry_sync_job(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        expected_version: int,
        error_code: str,
        available_at: datetime,
        now: datetime,
    ) -> OfficialSourceSyncJob | None:
        job = await self._finish_sync_job(
            sync_job_id=sync_job_id,
            worker_id=worker_id,
            lease_token=lease_token,
            expected_version=expected_version,
            status="retry_pending",
            error_code=error_code,
            available_at=available_at,
            now=now,
        )
        return self._append_attempt(
            job=job, worker_id=worker_id, outcome="retry_pending", error_code=error_code
        )

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceSyncJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def fail_sync_job(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> OfficialSourceSyncJob | None:
        job = await self._finish_sync_job(
            sync_job_id=sync_job_id,
            worker_id=worker_id,
            lease_token=lease_token,
            expected_version=expected_version,
            status="failed",
            error_code=error_code,
            available_at=None,
            now=now,
        )
        return self._append_attempt(job=job, worker_id=worker_id, outcome="failed", error_code=error_code)

    # 1. 输入：调用方传入的 self、now、retry_available_at、limit。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def recover_expired_sync_jobs(
        self,
        *,
        now: datetime,
        retry_available_at: datetime | None = None,
        limit: int | None = None,
    ) -> tuple[UUID, ...]:
        if limit is not None and limit <= 0:
            raise ValueError("recovery limit must be positive")
        statement = (
            select(OfficialSourceSyncJob)
            .where(
                OfficialSourceSyncJob.status == "processing",
                OfficialSourceSyncJob.lease_expires_at <= now,
                _source_is_active_and_current(),
            )
            .order_by(OfficialSourceSyncJob.lease_expires_at, OfficialSourceSyncJob.sync_job_id)
            .with_for_update(skip_locked=True)
        )
        if limit is not None:
            statement = statement.limit(limit)
        jobs = await self._session.scalars(statement)
        available_at = retry_available_at or now
        recovered: list[UUID] = []
        for job in jobs:
            result = await self._session.execute(
                update(OfficialSourceSyncJob)
                .execution_options(synchronize_session=False)
                .where(
                    OfficialSourceSyncJob.sync_job_id == job.sync_job_id,
                    OfficialSourceSyncJob.status == "processing",
                    OfficialSourceSyncJob.lease_token == job.lease_token,
                    OfficialSourceSyncJob.version == job.version,
                    OfficialSourceSyncJob.lease_expires_at <= now,
                    _source_is_active_and_current(),
                )
                .values(
                    status="retry_pending",
                    lease_owner=None,
                    lease_token=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                    error_code="lease_expired",
                    available_at=available_at,
                    version=OfficialSourceSyncJob.version + 1,
                )
                .returning(OfficialSourceSyncJob)
            )
            recovered_job = result.scalar_one_or_none()
            if recovered_job is None:
                continue
            await self._session.refresh(recovered_job)
            self._session.add(
                OfficialSourceSyncAttempt(
                    sync_job_id=recovered_job.sync_job_id,
                    attempt_number=recovered_job.attempts,
                    worker_id=job.lease_owner or "expired_worker",
                    outcome="lease_expired",
                    error_code="lease_expired",
                )
            )
            await self._enqueue_recovery(job=recovered_job)
            recovered.append(recovered_job.sync_job_id)
        return tuple(recovered)

    # 1. 输入：调用方传入的 self、source_ids、jurisdiction、applicability_date。
    # 2. 逻辑：按范围列出目标记录，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[OfficialSnapshot, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_approved_applicable_snapshots(
        self, *, source_ids: frozenset[UUID], jurisdiction: str, applicability_date: date
    ) -> tuple[OfficialSnapshot, ...]:
        if not source_ids:
            return ()
        rows = await self._session.scalars(
            select(OfficialSnapshot)
            .join(
                OfficialSnapshotLifecycleState,
                OfficialSnapshotLifecycleState.snapshot_id == OfficialSnapshot.snapshot_id,
            )
            .where(
                OfficialSnapshot.source_id.in_(source_ids),
                OfficialSnapshot.jurisdiction == jurisdiction,
                OfficialSnapshotLifecycleState.approval_status == "approved",
                OfficialSnapshotLifecycleState.activation_status == "active",
                OfficialSnapshot.effective_from <= applicability_date,
                (OfficialSnapshot.effective_to.is_(None))
                | (OfficialSnapshot.effective_to >= applicability_date),
            )
            .order_by(OfficialSnapshot.authority, OfficialSnapshot.snapshot_version.desc())
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、sync_job_id。
    # 2. 逻辑：原子申领待处理工作，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 SyncClaimRejected；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _claim_rejection(self, *, sync_job_id: UUID) -> SyncClaimRejected:
        job = await self._session.get(OfficialSourceSyncJob, sync_job_id)
        if job is None:
            return SyncClaimRejected(sync_job_id=sync_job_id, reason="not_found")
        if job.status == "processing":
            return SyncClaimRejected(sync_job_id=sync_job_id, reason="already_claimed")
        if job.status == "cancelled" or job.cancel_requested:
            return SyncClaimRejected(sync_job_id=sync_job_id, reason="cancelled")
        if not await self._source_is_current_for_job(job=job):
            return SyncClaimRejected(sync_job_id=sync_job_id, reason="stale_version")
        return SyncClaimRejected(sync_job_id=sync_job_id, reason="terminal")

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _source_is_current_for_job(self, *, job: OfficialSourceSyncJob) -> bool:
        return bool(
            await self._session.scalar(
                select(OfficialSourceAllowlist.source_id).where(
                    OfficialSourceAllowlist.source_id == job.source_id,
                    OfficialSourceAllowlist.lifecycle_status == "active",
                    OfficialSourceAllowlist.current_allowlist_version_id.is_not(None),
                    _configuration_version_matches(job.source_config_version),
                )
            )
        )

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、lease_token、expected_version、status、error_code、available_at、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceSyncJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _finish_sync_job(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        expected_version: int,
        status: str,
        error_code: str | None,
        available_at: datetime | None,
        now: datetime,
    ) -> OfficialSourceSyncJob | None:
        values: dict[str, object] = {
            "status": status,
            "error_code": error_code,
            "lease_owner": None,
            "lease_token": None,
            "lease_expires_at": None,
            "heartbeat_at": None,
            "version": OfficialSourceSyncJob.version + 1,
        }
        if available_at is not None:
            values["available_at"] = available_at
        result = await self._session.execute(
            update(OfficialSourceSyncJob)
            .execution_options(synchronize_session=False)
            .where(
                OfficialSourceSyncJob.sync_job_id == sync_job_id,
                OfficialSourceSyncJob.status == "processing",
                OfficialSourceSyncJob.lease_owner == worker_id,
                OfficialSourceSyncJob.lease_token == lease_token,
                OfficialSourceSyncJob.version == expected_version,
                OfficialSourceSyncJob.lease_expires_at > now,
            )
            .values(**values)
            .returning(OfficialSourceSyncJob)
        )
        job = result.scalar_one_or_none()
        if job is None:
            return None
        await self._session.refresh(job)
        return job

    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _enqueue_recovery(self, *, job: OfficialSourceSyncJob) -> None:
        key = f"official.source.sync.recovery:{job.sync_job_id}:{job.version}"
        existing = await self._session.scalar(
            select(OutboxEvent.outbox_event_id).where(OutboxEvent.idempotency_key == key)
        )
        if existing is None:
            self._session.add(
                OutboxEvent(
                    scope_kind="platform",
                    tenant_id=None,
                    event_type="official.source.sync.requested",
                    reference_type="official_source_sync_job",
                    reference_id=job.sync_job_id,
                    routing_key="official_policy_sync",
                    idempotency_key=key,
                )
            )

    # 1. 输入：调用方传入的 self、job、worker_id、outcome、error_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceSyncJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _append_attempt(
        self,
        *,
        job: OfficialSourceSyncJob | None,
        worker_id: str,
        outcome: str,
        error_code: str | None,
    ) -> OfficialSourceSyncJob | None:
        if job is None:
            return None
        self._session.add(
            OfficialSourceSyncAttempt(
                sync_job_id=job.sync_job_id,
                attempt_number=job.attempts,
                worker_id=worker_id,
                outcome=outcome,
                error_code=error_code,
                metadata_json={},
            )
        )
        return job

    # 1. 输入：调用方传入的 self、source_id、source_config_version、result_kind、protected_etag、last_modified。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _upsert_conditional_validator(
        self,
        *,
        source_id: UUID,
        source_config_version: str,
        result_kind: Literal["not_modified", "fetched"],
        protected_etag: ProtectedConditionalEtag | None,
        last_modified: datetime | None,
    ) -> None:
        validator = await self.load_conditional_validator(
            source_id=source_id, source_config_version=source_config_version
        )
        if validator is None:
            if result_kind == "not_modified" and protected_etag is None and last_modified is None:
                return
            validator = OfficialSourceConditionalValidator(
                source_id=source_id,
                source_config_version=source_config_version,
                etag_ciphertext=protected_etag.ciphertext if protected_etag else None,
                etag_key_ref=protected_etag.key_ref if protected_etag else None,
                etag_fingerprint=protected_etag.fingerprint if protected_etag else None,
                last_modified=last_modified,
                version=1,
            )
            self._session.add(validator)
            return
        if result_kind == "fetched":
            validator.etag_ciphertext = protected_etag.ciphertext if protected_etag else None
            validator.etag_key_ref = protected_etag.key_ref if protected_etag else None
            validator.etag_fingerprint = protected_etag.fingerprint if protected_etag else None
            validator.last_modified = last_modified
        else:
            if protected_etag is not None:
                validator.etag_ciphertext = protected_etag.ciphertext
                validator.etag_key_ref = protected_etag.key_ref
                validator.etag_fingerprint = protected_etag.fingerprint
            if last_modified is not None:
                validator.last_modified = last_modified
        validator.version += 1


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ColumnElement[bool]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _source_is_active_and_current() -> ColumnElement[bool]:
    return exists(
        select(OfficialSourceAllowlist.source_id).where(
            OfficialSourceAllowlist.source_id == OfficialSourceSyncJob.source_id,
            OfficialSourceAllowlist.lifecycle_status == "active",
            OfficialSourceAllowlist.current_allowlist_version_id.is_not(None),
            _configuration_version_matches(OfficialSourceSyncJob.source_config_version),
        )
    )


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ColumnElement[bool]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _configuration_version_matches(value: object) -> ColumnElement[bool]:
    return func.replace(cast(OfficialSourceAllowlist.current_allowlist_version_id, String), "-", "") == (
        func.replace(value, "-", "")
    )


# 1. 输入：调用方传入的 job。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ClaimedOfficialSyncJob；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _claimed(job: OfficialSourceSyncJob) -> ClaimedOfficialSyncJob:
    if job.lease_owner is None or job.lease_token is None or job.lease_expires_at is None:
        raise RuntimeError("Claimed official sync job is missing lease data")
    return ClaimedOfficialSyncJob(
        sync_job_id=job.sync_job_id,
        source_id=job.source_id,
        source_config_version=job.source_config_version,
        lease_owner=job.lease_owner,
        lease_token=job.lease_token,
        lease_expires_at=job.lease_expires_at,
        attempt_number=job.attempts,
        version=job.version,
    )


# 1. 输入：调用方传入的 metadata。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _safe_response_metadata(metadata: Mapping[str, object]) -> dict[str, object]:
    allowed = {"status_code", "content_type", "content_length", "etag_fingerprint", "last_modified"}
    if set(metadata) - allowed:
        raise ValueError("response metadata contains a prohibited field")
    status_code = metadata.get("status_code")
    if type(status_code) is not int or not 100 <= status_code <= 599:
        raise ValueError("response metadata requires a valid status_code")
    if any(value is not None and not isinstance(value, (str, int, float, bool)) for value in metadata.values()):
        raise ValueError("response metadata must contain scalar values only")
    return dict(metadata)


# 1. 输入：调用方传入的 result_kind、response_metadata、content_hash。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _validate_receipt_result(
    *,
    result_kind: Literal["not_modified", "fetched"],
    response_metadata: Mapping[str, object],
    content_hash: str | None,
) -> None:
    status_code = response_metadata["status_code"]
    if type(status_code) is not int:
        raise ValueError("response metadata requires a valid status_code")
    if result_kind == "not_modified":
        if status_code != 304 or content_hash is not None:
            raise ValueError("not_modified receipts require HTTP 304 and no content hash")
        return
    if not 200 <= status_code < 300 or content_hash is None:
        raise ValueError("fetched receipts require a successful response and content hash")


# 1. 输入：调用方传入的 metadata、protected_etag。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _validate_protected_etag(
    *, metadata: Mapping[str, object], protected_etag: ProtectedConditionalEtag | None
) -> None:
    if protected_etag is None:
        return
    if metadata.get("etag_fingerprint") != protected_etag.fingerprint:
        raise ValueError("protected ETag fingerprint must match receipt metadata")
