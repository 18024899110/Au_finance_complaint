"""Immediate, auditable safety transitions for published historical experience."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.historical_experience.state_machines import transition_experience
from apps.api.app.domain.search_index.idempotency import (
    build_experience_search_index_idempotency_key,
)
from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.historical_experience import (
    ExperienceChunk,
    ExperienceIndexItem,
    ExperienceLifecycleEvent,
    ExperienceVersion,
    ExperienceVersionLifecycleState,
    HistoricalCaseExperience,
)
from apps.api.app.models.search_index import SearchIndexJob
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.draft_invalidation_service import DraftInvalidationService
from apps.api.app.services.historical_case_experience_service import HistoricalCaseExperienceService
from packages.schemas.experience import ExperienceLifecycleStatus
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.search_index_types import SearchCollectionFamily, SearchIndexOperation


class ExperienceLifecycleConflict(RuntimeError):
    """A safety transition no longer matches the durable version state."""


@dataclass(frozen=True, slots=True)
class ExperienceLifecycleResult:
    version_id: UUID
    lifecycle_status: ExperienceLifecycleStatus
    invalidated_draft_approval_ids: tuple[UUID, ...]


class ExperienceLifecycleService:
    """Suspend or withdraw before any asynchronous index cleanup is attempted.

    PostgreSQL is the retrieval authority, so a committed lifecycle transition immediately makes a
    stale Milvus projection ineligible. Physical deletion is intentionally a separate durable job.
    """

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、version_id、expected_state_version、target、reason_code、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceLifecycleResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def suspend_or_withdraw(
        self,
        *,
        actor: AuthorizedActor,
        version_id: UUID,
        expected_state_version: int,
        target: ExperienceLifecycleStatus,
        reason_code: str,
        operation_id: UUID,
    ) -> ExperienceLifecycleResult:
        if target not in {ExperienceLifecycleStatus.SUSPENDED, ExperienceLifecycleStatus.WITHDRAWN}:
            raise ExperienceLifecycleConflict("experience_safety_transition_target_invalid")
        if expected_state_version < 1:
            raise ExperienceLifecycleConflict("experience_state_version_invalid")
        if not reason_code.strip():
            raise ExperienceLifecycleConflict("experience_lifecycle_reason_required")
        HistoricalCaseExperienceService.authorize_emergency_stop(actor)

        async with self._transaction():
            state = await self._lock_state(actor.tenant_id, version_id)
            version = await self._lock_version(actor.tenant_id, version_id)
            if state is None or version is None:
                raise ExperienceLifecycleConflict("experience_version_not_found")
            if state.state_version != expected_state_version:
                raise ExperienceLifecycleConflict("stale_experience_lifecycle_state")
            transition_experience(
                ExperienceLifecycleStatus(state.lifecycle_status), target, reason_code=reason_code
            )
            experience = await self._lock_experience(actor.tenant_id, version.experience_id)
            if experience is None:
                raise ExperienceLifecycleConflict("experience_not_found")
            previous_status = state.lifecycle_status
            state.lifecycle_status = target.value
            state.state_version += 1
            experience.lifecycle_status = target.value
            experience.version += 1
            self._session.add(
                ExperienceLifecycleEvent(
                    tenant_id=actor.tenant_id,
                    experience_id=experience.experience_id,
                    version_id=version.version_id,
                    from_status=previous_status,
                    to_status=target.value,
                    reason_code=reason_code,
                    actor_id=actor.user_id,
                    operation_id=operation_id,
                    event_metadata={"safety_transition": True},
                )
            )
            invalidated = await DraftInvalidationService(self._session).invalidate_for_dependency_change(
                actor=actor,
                dependency_type="experience_version",
                dependency_id=version.version_id,
                dependency_version=version.version_no,
                reason_code=f"experience_{target.value}",
                operation_id=operation_id,
            )
            await self._schedule_milvus_deletes(
                tenant_id=actor.tenant_id,
                experience_id=experience.experience_id,
                version_id=version.version_id,
            )
            await self._audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor,
                    action=f"experience.{target.value}",
                    object_type="experience_version",
                    object_id=str(version_id),
                    data_classification="operational",
                    before_summary={"lifecycle_status": previous_status},
                    after_summary={"lifecycle_status": target.value},
                    metadata={
                        "operation_id": str(operation_id),
                        "invalidated_draft_approval_count": len(invalidated),
                    },
                )
            )
            return ExperienceLifecycleResult(
                version_id=version_id,
                lifecycle_status=target,
                invalidated_draft_approval_ids=invalidated,
            )

    # 1. 输入：调用方传入的 self、tenant_id、version_id、reason_code、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceLifecycleResult | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def suspend_for_rescan_failure(
        self,
        *,
        tenant_id: UUID,
        version_id: UUID,
        reason_code: str,
        operation_id: UUID,
    ) -> ExperienceLifecycleResult | None:
        """Fail closed for a worker-detected safety condition with a durable audit trail.

        This is deliberately not a human approval path.  It can only move a published version to
        suspended and records the same lifecycle, draft-invalidation, cleanup, and audit effects
        as an authorized emergency stop.
        """
        if not reason_code.strip():
            raise ExperienceLifecycleConflict("experience_lifecycle_reason_required")
        actor = _system_actor(tenant_id)
        async with self._transaction():
            state = await self._lock_state(tenant_id, version_id)
            version = await self._lock_version(tenant_id, version_id)
            if state is None or version is None:
                return None
            if state.lifecycle_status != ExperienceLifecycleStatus.PUBLISHED.value:
                return None
            experience = await self._lock_experience(tenant_id, version.experience_id)
            if experience is None:
                return None
            state.lifecycle_status = ExperienceLifecycleStatus.SUSPENDED.value
            state.state_version += 1
            experience.lifecycle_status = ExperienceLifecycleStatus.SUSPENDED.value
            experience.version += 1
            self._session.add(
                ExperienceLifecycleEvent(
                    tenant_id=tenant_id,
                    experience_id=experience.experience_id,
                    version_id=version_id,
                    from_status=ExperienceLifecycleStatus.PUBLISHED.value,
                    to_status=ExperienceLifecycleStatus.SUSPENDED.value,
                    reason_code=reason_code,
                    actor_id=None,
                    operation_id=operation_id,
                    event_metadata={"safety_transition": True, "trigger": "rescan"},
                )
            )
            invalidated = await DraftInvalidationService(self._session).invalidate_for_dependency_change(
                actor=actor,
                dependency_type="experience_version",
                dependency_id=version_id,
                dependency_version=version.version_no,
                reason_code="experience_suspended",
                operation_id=operation_id,
            )
            await self._schedule_milvus_deletes(
                tenant_id=tenant_id,
                experience_id=experience.experience_id,
                version_id=version_id,
            )
            await self._audit.record(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor=actor,
                    action="experience.suspended_by_rescan",
                    object_type="experience_version",
                    object_id=str(version_id),
                    data_classification="operational",
                    before_summary={"lifecycle_status": ExperienceLifecycleStatus.PUBLISHED.value},
                    after_summary={"lifecycle_status": ExperienceLifecycleStatus.SUSPENDED.value},
                    metadata={
                        "operation_id": str(operation_id),
                        "reason_code": reason_code,
                        "invalidated_draft_approval_count": len(invalidated),
                    },
                )
            )
            return ExperienceLifecycleResult(
                version_id=version_id,
                lifecycle_status=ExperienceLifecycleStatus.SUSPENDED,
                invalidated_draft_approval_ids=invalidated,
            )

    # 1. 输入：调用方传入的 self、tenant_id、experience_id、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _schedule_milvus_deletes(
        self, *, tenant_id: UUID, experience_id: UUID, version_id: UUID
    ) -> None:
        """Persist idempotent physical cleanup after PostgreSQL has already stopped retrieval."""
        rows = await self._session.execute(
            select(ExperienceChunk, ExperienceIndexItem)
            .join(
                ExperienceIndexItem,
                (ExperienceIndexItem.tenant_id == ExperienceChunk.tenant_id)
                & (ExperienceIndexItem.version_id == ExperienceChunk.version_id)
                & (ExperienceIndexItem.chunk_id == ExperienceChunk.chunk_id),
            )
            .where(
                ExperienceChunk.tenant_id == tenant_id,
                ExperienceChunk.version_id == version_id,
                ExperienceChunk.chunk_kind == "child",
            )
        )
        for chunk, index_item in rows.tuples():
            embedding_config_version, retrieval_config_version = index_item.processing_config_version.split(
                ":", maxsplit=1
            )
            key = build_experience_search_index_idempotency_key(
                experience_id=experience_id,
                version_id=version_id,
                operation=SearchIndexOperation.DELETE_CHUNK,
                chunk_id=chunk.chunk_id,
                physical_collection=index_item.physical_collection,
                processing_config_version=index_item.processing_config_version,
            )
            existing = await self._session.scalar(
                select(SearchIndexJob.job_id).where(SearchIndexJob.idempotency_key == key)
            )
            if existing is not None:
                continue
            job = SearchIndexJob(
                scope_kind=KnowledgeScopeKind.TENANT.value,
                tenant_id=tenant_id,
                operation=SearchIndexOperation.DELETE_CHUNK.value,
                collection_family=SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value,
                physical_collection=index_item.physical_collection,
                source_id=experience_id,
                source_version_id=version_id,
                chunk_id=chunk.chunk_id,
                expected_content_hash=chunk.content_hash,
                embedding_config_version=embedding_config_version,
                retrieval_config_version=retrieval_config_version,
                idempotency_key=key,
            )
            self._session.add(job)
            await self._session.flush()
            self._session.add(
                OutboxEvent(
                    scope_kind=KnowledgeScopeKind.TENANT.value,
                    tenant_id=tenant_id,
                    event_type="search.index.requested",
                    reference_type="search_index_job",
                    reference_id=job.job_id,
                    routing_key="milvus_index",
                    idempotency_key=f"search.index.requested:{job.job_id}",
                )
            )

    # 1. 输入：调用方传入的 self、tenant_id、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceVersionLifecycleState | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lock_state(
        self, tenant_id: UUID, version_id: UUID
    ) -> ExperienceVersionLifecycleState | None:
        value = await self._session.scalar(
            select(ExperienceVersionLifecycleState)
            .where(
                ExperienceVersionLifecycleState.tenant_id == tenant_id,
                ExperienceVersionLifecycleState.version_id == version_id,
            )
            .with_for_update()
        )
        return value if isinstance(value, ExperienceVersionLifecycleState) else None

    # 1. 输入：调用方传入的 self、tenant_id、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lock_version(self, tenant_id: UUID, version_id: UUID) -> ExperienceVersion | None:
        value = await self._session.scalar(
            select(ExperienceVersion)
            .where(ExperienceVersion.tenant_id == tenant_id, ExperienceVersion.version_id == version_id)
            .with_for_update()
        )
        return value if isinstance(value, ExperienceVersion) else None

    # 1. 输入：调用方传入的 self、tenant_id、experience_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceLifecycleService 所属的业务约束。
    # 3. 输出：返回签名约定的 HistoricalCaseExperience | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lock_experience(
        self, tenant_id: UUID, experience_id: UUID
    ) -> HistoricalCaseExperience | None:
        value = await self._session.scalar(
            select(HistoricalCaseExperience)
            .where(
                HistoricalCaseExperience.tenant_id == tenant_id,
                HistoricalCaseExperience.experience_id == experience_id,
            )
            .with_for_update()
        )
        return value if isinstance(value, HistoricalCaseExperience) else None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceLifecycleService 所属的业务约束。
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


# 1. 输入：调用方传入的 tenant_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AuthorizedActor；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _system_actor(tenant_id: UUID) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=UUID(int=0),
        actor_type=ActorType.SYSTEM,
        user_id=None,
        tenant_id=tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="experience-rescan",
        display_name="Experience rescan safety controller",
    )
