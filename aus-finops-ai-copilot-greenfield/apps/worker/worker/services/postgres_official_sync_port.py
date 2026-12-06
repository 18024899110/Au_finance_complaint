"""Short-transaction Worker adapter for official-source synchronization."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.app.repositories.official_source_repository import OfficialSourceRepository
from apps.worker.worker.policy.sync_runner import (
    OfficialSyncLease,
    OfficialSyncProcessingResult,
)
from packages.policy_sources.contracts import (
    ApprovedOfficialSource,
    ConditionalEtagProtector,
    ConditionalFetchHeaders,
    OfficialFetchResult,
    ProtectedConditionalEtag,
)
from packages.schemas.policy_types import ClaimedOfficialSyncJob, SyncClaimRejected


class PostgresOfficialSyncPort:
    # 1. 输入：调用方传入的 self、session_factory、etag_protector。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        etag_protector: ConditionalEtagProtector | None = None,
    ) -> None:
        self._sessions = session_factory
        self._etag_protector = etag_protector

    # 1. 输入：调用方传入的 self、sync_job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncLease | SyncClaimRejected；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def claim(
        self,
        *,
        sync_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> OfficialSyncLease | SyncClaimRejected:
        async with self._sessions() as session, session.begin():
            claimed = await OfficialSourceRepository(session).claim_sync_job(
                sync_job_id=sync_job_id,
                worker_id=worker_id,
                lease_token=lease_token,
                now=now,
                lease_until=lease_until,
            )
        return _lease(claimed) if isinstance(claimed, ClaimedOfficialSyncJob) else claimed

    # 1. 输入：调用方传入的 self、source_id、source_config_version。
    # 2. 逻辑：加载持久化或外部数据，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 ApprovedOfficialSource | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def load_approved_source(
        self, *, source_id: UUID, source_config_version: str
    ) -> ApprovedOfficialSource | None:
        async with self._sessions() as session:
            return await OfficialSourceRepository(session).load_approved_source(
                source_id=source_id,
                source_config_version=source_config_version,
            )

    # 1. 输入：调用方传入的 self、source_id、source_config_version。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 ConditionalFetchHeaders；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def conditional_headers(
        self, *, source_id: UUID, source_config_version: str
    ) -> ConditionalFetchHeaders:
        async with self._sessions() as session:
            validator = await OfficialSourceRepository(session).load_conditional_validator(
                source_id=source_id,
                source_config_version=source_config_version,
            )
        if validator is None:
            return ConditionalFetchHeaders()
        protected = _protected_etag(
            ciphertext=validator.etag_ciphertext,
            key_ref=validator.etag_key_ref,
            fingerprint=validator.etag_fingerprint,
        )
        protector = self._etag_protector
        if protected is None:
            if_none_match = None
        else:
            if protector is None:
                raise RuntimeError("official sync ETag protector is not configured")
            if_none_match = protector.open(protected=protected)
        return ConditionalFetchHeaders(
            if_none_match=if_none_match,
            if_modified_since=validator.last_modified,
        )

    # 1. 输入：调用方传入的 self、lease。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def is_cancel_requested(self, *, lease: OfficialSyncLease) -> bool:
        async with self._sessions() as session:
            return await OfficialSourceRepository(session).is_cancel_requested(
                sync_job_id=lease.sync_job_id,
                worker_id=lease.lease_owner,
                lease_token=lease.lease_token,
                expected_version=lease.version,
            )

    # 1. 输入：调用方传入的 self、lease、now、lease_until。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncLease | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def heartbeat(
        self, *, lease: OfficialSyncLease, now: datetime, lease_until: datetime
    ) -> OfficialSyncLease | None:
        async with self._sessions() as session, session.begin():
            claimed = await OfficialSourceRepository(session).heartbeat_sync_job(
                sync_job_id=lease.sync_job_id,
                worker_id=lease.lease_owner,
                lease_token=lease.lease_token,
                expected_version=lease.version,
                now=now,
                lease_until=lease_until,
            )
        return _lease(claimed) if claimed is not None else None

    # 1. 输入：调用方传入的 self、lease、fetched、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete_not_modified(
        self, *, lease: OfficialSyncLease, fetched: OfficialFetchResult, now: datetime
    ) -> bool:
        return await self._complete(
            lease=lease,
            fetched=fetched,
            result_kind="not_modified",
            content_hash=None,
            now=now,
        )

    # 1. 输入：调用方传入的 self、lease、fetched、processed、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete_processed(
        self,
        *,
        lease: OfficialSyncLease,
        fetched: OfficialFetchResult,
        processed: OfficialSyncProcessingResult,
        now: datetime,
    ) -> bool:
        if processed.content_hash is None:
            raise ValueError("processed official sync completion requires a content hash")
        return await self._complete(
            lease=lease,
            fetched=fetched,
            result_kind="fetched",
            content_hash=processed.content_hash,
            now=now,
        )

    # 1. 输入：调用方传入的 self、lease、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def cancelled(self, *, lease: OfficialSyncLease, now: datetime) -> bool:
        async with self._sessions() as session, session.begin():
            job = await OfficialSourceRepository(session).cancelled_sync_job(
                sync_job_id=lease.sync_job_id,
                worker_id=lease.lease_owner,
                lease_token=lease.lease_token,
                expected_version=lease.version,
                now=now,
            )
        return job is not None

    # 1. 输入：调用方传入的 self、lease、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def retry_pending(self, *, lease: OfficialSyncLease, error_code: str, now: datetime) -> bool:
        async with self._sessions() as session, session.begin():
            job = await OfficialSourceRepository(session).retry_sync_job(
                sync_job_id=lease.sync_job_id,
                worker_id=lease.lease_owner,
                lease_token=lease.lease_token,
                expected_version=lease.version,
                error_code=error_code,
                available_at=now,
                now=now,
            )
        return job is not None

    # 1. 输入：调用方传入的 self、lease、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def fail(self, *, lease: OfficialSyncLease, error_code: str, now: datetime) -> bool:
        async with self._sessions() as session, session.begin():
            job = await OfficialSourceRepository(session).fail_sync_job(
                sync_job_id=lease.sync_job_id,
                worker_id=lease.lease_owner,
                lease_token=lease.lease_token,
                expected_version=lease.version,
                error_code=error_code,
                now=now,
            )
        return job is not None

    # 1. 输入：调用方传入的 self、lease、fetched、result_kind、content_hash、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresOfficialSyncPort 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _complete(
        self,
        *,
        lease: OfficialSyncLease,
        fetched: OfficialFetchResult,
        result_kind: Literal["not_modified", "fetched"],
        content_hash: str | None,
        now: datetime,
    ) -> bool:
        async with self._sessions() as session, session.begin():
            receipt = await OfficialSourceRepository(session).complete_sync_job(
                sync_job_id=lease.sync_job_id,
                worker_id=lease.lease_owner,
                lease_token=lease.lease_token,
                expected_version=lease.version,
                now=now,
                result_kind=result_kind,
                response_metadata=_receipt_metadata(fetched),
                content_hash=content_hash,
                protected_etag=fetched.protected_etag,
                last_modified=fetched.last_modified,
            )
        return receipt is not None


# 1. 输入：调用方传入的 claimed。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialSyncLease；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _lease(claimed: ClaimedOfficialSyncJob) -> OfficialSyncLease:
    return OfficialSyncLease(
        sync_job_id=claimed.sync_job_id,
        source_id=claimed.source_id,
        source_config_version=claimed.source_config_version,
        lease_owner=claimed.lease_owner,
        lease_token=claimed.lease_token,
        lease_expires_at=claimed.lease_expires_at,
        attempt_number=claimed.attempt_number,
        version=claimed.version,
    )


# 1. 输入：调用方传入的 ciphertext、key_ref、fingerprint。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ProtectedConditionalEtag | None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _protected_etag(
    *, ciphertext: str | None, key_ref: str | None, fingerprint: str | None
) -> ProtectedConditionalEtag | None:
    if ciphertext is None and key_ref is None and fingerprint is None:
        return None
    if ciphertext is None or key_ref is None or fingerprint is None:
        raise ValueError("official source validator has incomplete protected ETag fields")
    return ProtectedConditionalEtag(ciphertext=ciphertext, key_ref=key_ref, fingerprint=fingerprint)


# 1. 输入：调用方传入的 fetched。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _receipt_metadata(fetched: OfficialFetchResult) -> dict[str, object]:
    metadata: dict[str, object] = {
        "status_code": fetched.status_code,
        "content_type": fetched.content_type,
    }
    if fetched.content_length is not None:
        metadata["content_length"] = fetched.content_length
    if fetched.etag_fingerprint is not None:
        metadata["etag_fingerprint"] = fetched.etag_fingerprint
    if fetched.last_modified is not None:
        metadata["last_modified"] = fetched.last_modified.isoformat()
    return metadata
