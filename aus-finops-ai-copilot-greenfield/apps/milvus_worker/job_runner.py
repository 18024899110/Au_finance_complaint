"""Claim, upsert, Strong-read and CAS-complete one authoritative Child index job."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID, uuid4

from apps.api.app.domain.search_index.idempotency import build_experience_milvus_entity_id
from apps.milvus_worker.experience_projection_builder import MilvusExperienceProjection
from apps.milvus_worker.policy_projection_builder import (
    OfficialPolicyProjection,
    TenantPolicyProjection,
)
from apps.milvus_worker.projection_builder import MilvusChunkProjection
from apps.milvus_worker.strong_verifier import (
    StrongVerificationResult,
    verify_strong_delete_readback,
    verify_strong_readback,
)
from packages.retrieval.milvus_access import (
    MilvusOperation,
    MilvusServiceAccount,
    require_milvus_capability,
)
from packages.schemas.search_index_types import ClaimedSearchIndexJob, SearchIndexOperation

MilvusIndexProjection = (
    MilvusChunkProjection | TenantPolicyProjection | OfficialPolicyProjection | MilvusExperienceProjection
)


class IndexJobRepository(Protocol):
    # 1. 输入：调用方传入的 self、job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 IndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedSearchIndexJob | object | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def claim(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedSearchIndexJob | object | None: ...

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、now、lease_until。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 IndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedSearchIndexJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def heartbeat(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedSearchIndexJob | None: ...

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、verification_id、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 IndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 object | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete_chunk_after_strong_readback(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        verification_id: UUID,
        now: datetime,
    ) -> object | None: ...

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、verification_ref、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 IndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 object | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete_after_verification(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        verification_ref: UUID,
        now: datetime,
    ) -> object | None: ...

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、verification_id、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 IndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 object | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def complete_delete_after_strong_readback(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        verification_id: UUID,
        now: datetime,
    ) -> object | None: ...

    # 1. 输入：调用方传入的 self、job_id、lease_owner、lease_token、expected_version、error_code、now。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 IndexJobRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def retry_pending(
        self,
        *,
        job_id: UUID,
        lease_owner: str,
        lease_token: UUID,
        expected_version: int,
        error_code: str,
        now: datetime,
    ) -> bool: ...


class ProjectionLoader(Protocol):
    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：加载持久化或外部数据，并遵守 ProjectionLoader 所属的业务约束。
    # 3. 输出：返回签名约定的 MilvusIndexProjection；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def load_projection(self, *, job: ClaimedSearchIndexJob) -> MilvusIndexProjection: ...


class MilvusIndexWriter(Protocol):
    # 1. 输入：调用方传入的 self、physical_collection、projection。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusIndexWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def upsert(self, *, physical_collection: str, projection: MilvusIndexProjection) -> None: ...

    # 1. 输入：调用方传入的 self、physical_collection、entity_id。
    # 2. 逻辑：删除或撤销目标记录，并遵守 MilvusIndexWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def delete_by_entity_id(self, *, physical_collection: str, entity_id: str) -> None: ...

    # 1. 输入：调用方传入的 self、physical_collection、entity_id。
    # 2. 逻辑：按受控条件查询数据，并遵守 MilvusIndexWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, object] | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def query_by_entity_id(
        self, *, physical_collection: str, entity_id: str
    ) -> dict[str, object] | None: ...


class VerificationRecord(Protocol):
    verification_id: UUID


class VerificationStore(Protocol):
    # 1. 输入：调用方传入的 self、job_id、scope_kind、tenant_id、physical_collection、entity_id、expected_content_hash、observed_identity_hash、observed_projection_hash、consistency_level、status、observed_metadata。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 VerificationStore 所属的业务约束。
    # 3. 输出：返回签名约定的 VerificationRecord；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def record(
        self,
        *,
        job_id: UUID,
        scope_kind: str,
        tenant_id: UUID | None,
        physical_collection: str,
        entity_id: str,
        expected_content_hash: str,
        observed_identity_hash: str,
        observed_projection_hash: str,
        consistency_level: str,
        status: str,
        observed_metadata: Mapping[str, object],
    ) -> VerificationRecord: ...


class SourceReconciler(Protocol):
    # 1. 输入：调用方传入的 self、job。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 SourceReconciler 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def reconcile(self, *, job: ClaimedSearchIndexJob) -> UUID: ...


class MilvusIndexJobRunner:
    # 1. 输入：调用方传入的 self、repository、loader、milvus、verifications、worker_id、lease_duration、heartbeat_interval、clock、reconciler。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusIndexJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        repository: IndexJobRepository,
        loader: ProjectionLoader,
        milvus: MilvusIndexWriter,
        verifications: VerificationStore,
        worker_id: str,
        lease_duration: timedelta,
        heartbeat_interval: timedelta,
        clock: Callable[[], datetime],
        reconciler: SourceReconciler | None = None,
    ) -> None:
        if (
            not worker_id.strip()
            or lease_duration <= timedelta()
            or heartbeat_interval <= timedelta()
            or heartbeat_interval >= lease_duration
        ):
            raise ValueError("worker identity and bounded lease heartbeat configuration are required")
        require_milvus_capability(MilvusServiceAccount.INDEX_WORKER, MilvusOperation.UPSERT)
        require_milvus_capability(MilvusServiceAccount.INDEX_WORKER, MilvusOperation.DELETE)
        require_milvus_capability(
            MilvusServiceAccount.INDEX_WORKER, MilvusOperation.QUERY_BY_ENTITY_ID
        )
        self._repository = repository
        self._loader = loader
        self._milvus = milvus
        self._verifications = verifications
        self._worker_id = worker_id
        self._lease_duration = lease_duration
        self._heartbeat_interval = heartbeat_interval
        self._clock = clock
        self._reconciler = reconciler

    # 1. 输入：调用方传入的 self、job_id。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 MilvusIndexJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def run(self, *, job_id: UUID) -> None:
        now = self._clock()
        claimed = await self._repository.claim(
            job_id=job_id,
            worker_id=self._worker_id,
            lease_token=uuid4(),
            now=now,
            lease_until=now + self._lease_duration,
        )
        if not isinstance(claimed, ClaimedSearchIndexJob):
            return
        keeper = _LeaseKeeper(
            repository=self._repository,
            claimed=claimed,
            lease_duration=self._lease_duration,
            heartbeat_interval=self._heartbeat_interval,
            clock=self._clock,
        )
        await keeper.start()
        try:
            await self._run_claimed(keeper)
        finally:
            await keeper.stop()

    # 1. 输入：调用方传入的 self、keeper。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 MilvusIndexJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _run_claimed(self, keeper: _LeaseKeeper) -> None:
        claimed = keeper.claimed
        if claimed.operation is SearchIndexOperation.RECONCILE_SOURCE:
            await self._reconcile_source(keeper)
            return
        if claimed.operation is SearchIndexOperation.DELETE_CHUNK:
            await self._delete_chunk(keeper)
            return
        if claimed.operation is not SearchIndexOperation.UPSERT_CHUNK:
            await self._retry(claimed, "unsupported_index_operation")
            return
        try:
            projection = await self._loader.load_projection(job=claimed)
        except Exception:
            if not keeper.has_lost_lease():
                await self._retry(keeper.claimed, "index_projection_load_failed")
            return
        try:
            await self._milvus.upsert(
                physical_collection=claimed.physical_collection,
                projection=projection,
            )
            observed = await self._milvus.query_by_entity_id(
                physical_collection=claimed.physical_collection,
                entity_id=projection.entity_id,
            )
        except Exception:
            if not keeper.has_lost_lease():
                await self._retry(keeper.claimed, "milvus_operation_failed")
            return
        if keeper.has_lost_lease():
            return
        claimed = keeper.claimed
        verification = verify_strong_readback(expected=projection, observed=observed or {})
        record = await self._record_verification(
            claimed=claimed,
            projection=projection,
            verification=verification,
        )
        if keeper.has_lost_lease():
            return
        if not verification.verified:
            await self._retry(keeper.claimed, "milvus_strong_readback_mismatch")
            return
        claimed = keeper.claimed
        await self._repository.complete_chunk_after_strong_readback(
            job_id=claimed.job_id,
            lease_owner=claimed.lease_owner,
            lease_token=claimed.lease_token,
            expected_version=claimed.version,
            verification_id=record.verification_id,
            now=self._clock(),
        )

    # 1. 输入：调用方传入的 self、keeper。
    # 2. 逻辑：删除或撤销目标记录，并遵守 MilvusIndexJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _delete_chunk(self, keeper: _LeaseKeeper) -> None:
        claimed = keeper.claimed
        if (
            claimed.collection_family.value != "tenant_experience_chunks"
            or claimed.chunk_id is None
        ):
            await self._retry(claimed, "unsupported_delete_operation")
            return
        entity_id = build_experience_milvus_entity_id(
            experience_id=claimed.source_id,
            version_id=claimed.source_version_id,
            chunk_id=claimed.chunk_id,
            processing_config_version=(
                f"{claimed.embedding_config_version}:{claimed.retrieval_config_version}"
            ),
        )
        try:
            await self._milvus.delete_by_entity_id(
                physical_collection=claimed.physical_collection, entity_id=entity_id
            )
            observed = await self._milvus.query_by_entity_id(
                physical_collection=claimed.physical_collection, entity_id=entity_id
            )
        except Exception:
            if not keeper.has_lost_lease():
                await self._retry(keeper.claimed, "milvus_delete_failed")
            return
        if keeper.has_lost_lease():
            return
        verification = verify_strong_delete_readback(entity_id=entity_id, observed=observed)
        record = await self._verifications.record(
            job_id=claimed.job_id,
            scope_kind=claimed.scope_kind.value,
            tenant_id=claimed.tenant_id,
            physical_collection=claimed.physical_collection,
            entity_id=entity_id,
            expected_content_hash=claimed.expected_content_hash,
            observed_identity_hash=verification.identity_hash,
            observed_projection_hash=verification.projection_hash,
            consistency_level="strong",
            status="verified" if verification.verified else "mismatch",
            observed_metadata=verification.metadata,
        )
        if keeper.has_lost_lease():
            return
        if not verification.verified:
            await self._retry(keeper.claimed, "milvus_delete_strong_readback_mismatch")
            return
        current = keeper.claimed
        await self._repository.complete_delete_after_strong_readback(
            job_id=current.job_id,
            lease_owner=current.lease_owner,
            lease_token=current.lease_token,
            expected_version=current.version,
            verification_id=record.verification_id,
            now=self._clock(),
        )

    # 1. 输入：调用方传入的 self、keeper。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusIndexJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _reconcile_source(self, keeper: _LeaseKeeper) -> None:
        if self._reconciler is None:
            await self._retry(keeper.claimed, "source_reconciliation_not_configured")
            return
        try:
            manifest_id = await self._reconciler.reconcile(job=keeper.claimed)
        except Exception:
            if not keeper.has_lost_lease():
                await self._retry(keeper.claimed, "source_reconciliation_failed")
            return
        if keeper.has_lost_lease():
            return
        claimed = keeper.claimed
        await self._repository.complete_after_verification(
            job_id=claimed.job_id,
            lease_owner=claimed.lease_owner,
            lease_token=claimed.lease_token,
            expected_version=claimed.version,
            verification_ref=manifest_id,
            now=self._clock(),
        )

    # 1. 输入：调用方传入的 self、claimed、projection、verification。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 MilvusIndexJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 VerificationRecord；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _record_verification(
        self,
        *,
        claimed: ClaimedSearchIndexJob,
        projection: MilvusIndexProjection,
        verification: StrongVerificationResult,
    ) -> VerificationRecord:
        return await self._verifications.record(
            job_id=claimed.job_id,
            scope_kind=claimed.scope_kind.value,
            tenant_id=claimed.tenant_id,
            physical_collection=claimed.physical_collection,
            entity_id=projection.entity_id,
            expected_content_hash=claimed.expected_content_hash,
            observed_identity_hash=verification.identity_hash,
            observed_projection_hash=verification.projection_hash,
            consistency_level="strong",
            status="verified" if verification.verified else "mismatch",
            observed_metadata=verification.metadata,
        )

    # 1. 输入：调用方传入的 self、claimed、error_code。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusIndexJobRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _retry(self, claimed: ClaimedSearchIndexJob, error_code: str) -> None:
        await self._repository.retry_pending(
            job_id=claimed.job_id,
            lease_owner=claimed.lease_owner,
            lease_token=claimed.lease_token,
            expected_version=claimed.version,
            error_code=error_code,
            now=self._clock(),
        )


class _LeaseKeeper:
    """Renew one Job lease until completion or a CAS loss.

    The interval is injected from the approved reliability configuration. A lost lease prevents
    this worker from performing any later durable transition; the Watchdog owns recovery.
    """

    # 1. 输入：调用方传入的 self、repository、claimed、lease_duration、heartbeat_interval、clock。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _LeaseKeeper 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        repository: IndexJobRepository,
        claimed: ClaimedSearchIndexJob,
        lease_duration: timedelta,
        heartbeat_interval: timedelta,
        clock: Callable[[], datetime],
    ) -> None:
        self._repository = repository
        self.claimed = claimed
        self._lease_duration = lease_duration
        self._heartbeat_interval = heartbeat_interval
        self._clock = clock
        self._stopping = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self.lease_lost = False

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _LeaseKeeper 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：判断目标状态或关系是否存在，并遵守 _LeaseKeeper 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def has_lost_lease(self) -> bool:
        return self.lease_lost

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _LeaseKeeper 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def stop(self) -> None:
        self._stopping.set()
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：运行一个受控的工作单元，并遵守 _LeaseKeeper 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def _run(self) -> None:
        while not self._stopping.is_set():
            await asyncio.sleep(self._heartbeat_interval.total_seconds())
            if self._stopping.is_set():
                return
            current = self.claimed
            now = self._clock()
            try:
                renewed = await self._repository.heartbeat(
                    job_id=current.job_id,
                    lease_owner=current.lease_owner,
                    lease_token=current.lease_token,
                    expected_version=current.version,
                    now=now,
                    lease_until=now + self._lease_duration,
                )
            except Exception:
                self.lease_lost = True
                return
            if renewed is None:
                self.lease_lost = True
                return
            self.claimed = renewed
