"""Human review and technical activation for immutable official policy snapshots."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.search_index.idempotency import build_search_index_idempotency_key
from apps.api.app.models.attachment import SourceChunk
from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotDiff,
    OfficialSnapshotLifecycleEvent,
    OfficialSnapshotLifecycleState,
    OfficialSourceAllowlist,
    OfficialSyncReceipt,
)
from apps.api.app.models.search_index import SearchIndexJob, SourceIndexManifest
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import (
    AuthorizationDenied,
    has_base_permission,
    require_collection_activation_executor,
    require_human_actor,
)
from apps.api.app.security.types import AuthorizedActor, HumanRole
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.source_index_planning_service import (
    SourceIndexPlanningConflict,
    SourceIndexPlanningRequest,
    SourceIndexPlanningService,
)
from packages.policy_sources.snapshot_diff import SnapshotStructure, build_snapshot_diff
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.policy_types import (
    OfficialSnapshotRef,
    PolicyActivationStatus,
    PolicyApprovalStatus,
)
from packages.schemas.search_index_types import SearchCollectionFamily, SearchIndexOperation


class OfficialSnapshotConflict(ValueError):
    """An official snapshot cannot make the requested lifecycle transition."""


class OfficialSnapshotService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、source_id、source_config_version、requested_at、final_canonical_url、response_metadata、content_hash、result_kind、safety_manifest_ref。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncReceipt；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def record_sync_receipt(
        self,
        *,
        source_id: UUID,
        source_config_version: str,
        requested_at: datetime,
        final_canonical_url: str,
        response_metadata: dict[str, object],
        content_hash: str,
        result_kind: str,
        safety_manifest_ref: str,
    ) -> OfficialSyncReceipt:
        """Persist a content-free receipt; duplicate delivery returns the original receipt."""

        async with self._session.begin():
            existing = await self._session.scalar(
                select(OfficialSyncReceipt).where(
                    OfficialSyncReceipt.source_id == source_id,
                    OfficialSyncReceipt.source_config_version == source_config_version,
                    OfficialSyncReceipt.content_hash == content_hash,
                )
            )
            if existing is not None:
                return existing
            receipt = OfficialSyncReceipt(
                source_id=source_id,
                source_config_version=source_config_version,
                requested_at=requested_at,
                final_canonical_url=final_canonical_url,
                response_metadata=response_metadata,
                content_hash=content_hash,
                result_kind=result_kind,
                safety_manifest_ref=safety_manifest_ref,
            )
            self._session.add(receipt)
            await self._session.flush()
            return receipt

    # 1. 输入：调用方传入的 self、source_id、source_version_id、effective_from、effective_to、candidate_structure、previous_structure。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSnapshotRef | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def register_changed_snapshot(
        self,
        *,
        source_id: UUID,
        source_version_id: UUID,
        effective_from: date,
        effective_to: date | None,
        candidate_structure: SnapshotStructure,
        previous_structure: SnapshotStructure | None,
    ) -> OfficialSnapshotRef | None:
        """Create a pending-review snapshot only when safe processed content changed.

        The caller supplies only structural hashes from the Plan 03 processor, never raw markup.
        """

        async with self._session.begin():
            source = await self._source(source_id)
            if source.lifecycle_status != "active":
                raise OfficialSnapshotConflict("official_source_not_ready_for_snapshot")
            version = await self._source_version(source_id=source_id, source_version_id=source_version_id)
            if (
                version.processing_status not in {"ready", "ready_with_warning"}
                or version.sanitized_storage_ref is None
                or version.sanitized_checksum is None
            ):
                raise OfficialSnapshotConflict("official_snapshot_source_not_safely_processed")
            latest = await self._latest_snapshot(source_id)
            if latest is not None and latest.content_hash == version.sanitized_checksum:
                return None
            if source.pending_snapshot_id is not None:
                raise OfficialSnapshotConflict("official_source_not_ready_for_snapshot")
            snapshot_id = uuid4()
            diff = build_snapshot_diff(
                previous_snapshot_id=latest.snapshot_id if latest else None,
                candidate_snapshot_id=snapshot_id,
                previous=previous_structure,
                candidate=candidate_structure,
            )
            diff_record = OfficialSnapshotDiff(
                source_id=source_id,
                old_snapshot_id=diff.previous_snapshot_id,
                new_snapshot_id=snapshot_id,
                structural_change_summary={
                    "added_section_hashes": list(diff.added_section_hashes),
                    "removed_section_hashes": list(diff.removed_section_hashes),
                    "changed_section_hashes": list(diff.changed_section_hashes),
                    "effective_date_changed": diff.effective_date_changed,
                    "integrity_hash": diff.integrity_hash,
                },
                content_hash=version.sanitized_checksum,
                safety_findings={"codes": list(diff.safety_finding_codes)},
                review_classification="manual_review_required",
            )
            snapshot = OfficialSnapshot(
                snapshot_id=snapshot_id,
                source_id=source_id,
                source_version_id=source_version_id,
                authority=source.authority,
                jurisdiction=source.jurisdiction,
                snapshot_version=await self._next_snapshot_version(source_id),
                effective_from=effective_from,
                effective_to=effective_to,
                sanitized_object_ref=version.sanitized_storage_ref,
                diff_id=diff_record.diff_id,
                approval_status=PolicyApprovalStatus.NOT_SUBMITTED.value,
                activation_status=PolicyActivationStatus.PENDING_REVIEW.value,
                supersedes_snapshot_id=source.current_snapshot_id,
                content_hash=version.sanitized_checksum,
            )
            state = OfficialSnapshotLifecycleState(
                snapshot_id=snapshot_id,
                source_id=source_id,
                source_version_id=source_version_id,
                approval_status=PolicyApprovalStatus.NOT_SUBMITTED.value,
                activation_status=PolicyActivationStatus.PENDING_REVIEW.value,
                version=1,
            )
            source.pending_snapshot_id = snapshot_id
            source.version += 1
            self._session.add_all((diff_record, snapshot, state))
            self._event(state, "safe_processing_completed", None, "safe_processing_completed")
            await self._session.flush()
            return _snapshot_ref(snapshot, state)

    # 1. 输入：调用方传入的 self、actor、snapshot_id、decision、reason、expected_version、index_request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSnapshotRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decide_changed_snapshot(
        self,
        *,
        actor: AuthorizedActor,
        snapshot_id: UUID,
        decision: Literal["approve", "reject"],
        reason: str,
        expected_version: int,
        index_request: SourceIndexPlanningRequest | None = None,
    ) -> OfficialSnapshotRef:
        self._require_reviewer(actor)
        if not reason.strip():
            raise OfficialSnapshotConflict("official_snapshot_review_reason_required")
        async with self._session.begin():
            snapshot, state, source = await self._locked_snapshot(snapshot_id)
            if state.version != expected_version:
                raise OfficialSnapshotConflict("stale_official_snapshot_review")
            if (
                source.lifecycle_status != "active"
                or source.pending_snapshot_id != snapshot_id
                or state.approval_status != PolicyApprovalStatus.NOT_SUBMITTED.value
                or state.activation_status != PolicyActivationStatus.PENDING_REVIEW.value
            ):
                raise OfficialSnapshotConflict("official_snapshot_not_ready_for_review")
            if decision == "approve":
                if index_request is None:
                    raise OfficialSnapshotConflict("official_snapshot_index_request_required")
                self._validate_index_request(snapshot=snapshot, request=index_request)
                state.approval_status = PolicyApprovalStatus.APPROVED.value
                state.activation_status = PolicyActivationStatus.PENDING_INDEX.value
                state.version += 1
                self._event(state, "approved", actor.user_id, "human_official_snapshot_review")
                try:
                    await SourceIndexPlanningService(self._session).plan_in_transaction(
                        request=index_request
                    )
                except SourceIndexPlanningConflict as error:
                    raise OfficialSnapshotConflict("official_snapshot_index_planning_failed") from error
                action = "official_snapshot.approved"
            else:
                state.approval_status = PolicyApprovalStatus.REJECTED.value
                state.activation_status = PolicyActivationStatus.WITHDRAWN.value
                state.version += 1
                source.pending_snapshot_id = None
                source.version += 1
                self._event(state, "rejected", actor.user_id, "human_official_snapshot_review")
                action = "official_snapshot.rejected"
            await self._audit.record(
                AuditEvent(
                    tenant_id=None,
                    actor=actor,
                    action=action,
                    object_type="official_snapshot",
                    object_id=str(snapshot.snapshot_id),
                    data_classification="operational",
                    before_summary={"version": expected_version},
                    after_summary={
                        "approval_status": state.approval_status,
                        "activation_status": state.activation_status,
                        "version": state.version,
                    },
                    metadata={"source_id": str(source.source_id)},
                )
            )
            await self._session.flush()
            return _snapshot_ref(snapshot, state)

    # 1. 输入：调用方传入的 self、service_actor、snapshot_id、reconciliation_id、expected_source_state_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSnapshotRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def activate_verified_snapshot(
        self,
        *,
        service_actor: AuthorizedActor,
        snapshot_id: UUID,
        reconciliation_id: UUID,
        expected_source_state_version: int,
    ) -> OfficialSnapshotRef:
        require_collection_activation_executor(service_actor)
        async with self._session.begin():
            snapshot, state, source = await self._locked_snapshot(snapshot_id)
            if source.version != expected_source_state_version:
                raise OfficialSnapshotConflict("stale_official_source_activation")
            manifest = await self._session.get(SourceIndexManifest, reconciliation_id, with_for_update=True)
            if not self._manifest_proves_snapshot(manifest, snapshot):
                raise OfficialSnapshotConflict("official_snapshot_reconciliation_incomplete")
            assert manifest is not None
            if (
                source.pending_snapshot_id != snapshot.snapshot_id
                or state.approval_status != PolicyApprovalStatus.APPROVED.value
                or state.activation_status != PolicyActivationStatus.PENDING_INDEX.value
            ):
                raise OfficialSnapshotConflict("official_snapshot_not_pending_activation")
            previous = await self._current_snapshot_state(source)
            if previous is not None:
                previous.activation_status = PolicyActivationStatus.SUPERSEDED.value
                previous.version += 1
                self._event(previous, "superseded", None, "new_official_snapshot_activated")
                await self._enqueue_retirement(
                    state=previous,
                    manifest=manifest,
                )
            source.current_snapshot_id = snapshot.snapshot_id
            source.pending_snapshot_id = None
            source.version += 1
            state.activation_status = PolicyActivationStatus.ACTIVE.value
            state.version += 1
            self._event(state, "activated", None, "source_reconciliation_complete")
            await self._session.flush()
            return _snapshot_ref(snapshot, state)

    # 1. 输入：调用方传入的 self、snapshot_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[OfficialSnapshot, OfficialSnapshotLifecycleState, OfficialSourceAllowlist]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _locked_snapshot(
        self, snapshot_id: UUID
    ) -> tuple[OfficialSnapshot, OfficialSnapshotLifecycleState, OfficialSourceAllowlist]:
        snapshot = await self._session.scalar(
            select(OfficialSnapshot).where(OfficialSnapshot.snapshot_id == snapshot_id).with_for_update()
        )
        if snapshot is None:
            raise OfficialSnapshotConflict("official_snapshot_not_found")
        state = await self._session.get(OfficialSnapshotLifecycleState, snapshot_id, with_for_update=True)
        source = await self._source(snapshot.source_id)
        if state is None or state.source_id != snapshot.source_id:
            raise OfficialSnapshotConflict("official_snapshot_lifecycle_unavailable")
        return snapshot, state, source

    # 1. 输入：调用方传入的 self、source_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceAllowlist；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _source(self, source_id: UUID) -> OfficialSourceAllowlist:
        source = await self._session.scalar(
            select(OfficialSourceAllowlist)
            .where(OfficialSourceAllowlist.source_id == source_id)
            .with_for_update()
        )
        if source is None:
            raise OfficialSnapshotConflict("official_source_not_found")
        return source

    # 1. 输入：调用方传入的 self、source_id、source_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceSourceVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _source_version(self, *, source_id: UUID, source_version_id: UUID) -> EvidenceSourceVersion:
        source = await self._session.scalar(
            select(EvidenceSource).where(
                EvidenceSource.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                EvidenceSource.tenant_id.is_(None),
                EvidenceSource.source_id == source_id,
                EvidenceSource.source_kind == "official_regulator",
                EvidenceSource.lifecycle_status == "active",
            )
        )
        version = await self._session.scalar(
            select(EvidenceSourceVersion).where(
                EvidenceSourceVersion.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                EvidenceSourceVersion.tenant_id.is_(None),
                EvidenceSourceVersion.source_id == source_id,
                EvidenceSourceVersion.source_version_id == source_version_id,
            )
        )
        if source is None or version is None:
            raise OfficialSnapshotConflict("official_snapshot_source_not_found")
        return version

    # 1. 输入：调用方传入的 self、source_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSnapshot | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _latest_snapshot(self, source_id: UUID) -> OfficialSnapshot | None:
        snapshot = await self._session.scalar(
            select(OfficialSnapshot)
            .where(OfficialSnapshot.source_id == source_id)
            .order_by(OfficialSnapshot.snapshot_version.desc())
            .limit(1)
        )
        return snapshot if isinstance(snapshot, OfficialSnapshot) else None

    # 1. 输入：调用方传入的 self、source_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _next_snapshot_version(self, source_id: UUID) -> int:
        latest = await self._latest_snapshot(source_id)
        return 1 if latest is None else latest.snapshot_version + 1

    # 1. 输入：调用方传入的 self、source。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSnapshotLifecycleState | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _current_snapshot_state(
        self, source: OfficialSourceAllowlist
    ) -> OfficialSnapshotLifecycleState | None:
        if source.current_snapshot_id is None:
            return None
        return await self._session.get(
            OfficialSnapshotLifecycleState, source.current_snapshot_id, with_for_update=True
        )

    # 1. 输入：调用方传入的 self、state、manifest。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _enqueue_retirement(
        self, *, state: OfficialSnapshotLifecycleState, manifest: SourceIndexManifest
    ) -> None:
        chunks = (
            await self._session.scalars(
                select(SourceChunk).where(
                    SourceChunk.scope_kind == KnowledgeScopeKind.PLATFORM.value,
                    SourceChunk.tenant_id.is_(None),
                    SourceChunk.source_version_id == state.source_version_id,
                    SourceChunk.chunk_kind == "child",
                )
            )
        ).all()
        jobs = [
            SearchIndexJob(
                scope_kind=KnowledgeScopeKind.PLATFORM.value,
                tenant_id=None,
                operation=SearchIndexOperation.DELETE_CHUNK.value,
                collection_family=SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS.value,
                physical_collection=manifest.physical_collection,
                source_id=state.source_id,
                source_version_id=state.source_version_id,
                chunk_id=chunk.chunk_id,
                expected_content_hash=chunk.search_text_hash,
                embedding_config_version=manifest.embedding_config_version,
                retrieval_config_version=manifest.retrieval_config_version,
                idempotency_key=build_search_index_idempotency_key(
                    operation=SearchIndexOperation.DELETE_CHUNK,
                    collection_family=SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS,
                    physical_collection=manifest.physical_collection,
                    source_version_id=state.source_version_id,
                    chunk_id=chunk.chunk_id,
                    embedding_config_version=manifest.embedding_config_version,
                    retrieval_config_version=manifest.retrieval_config_version,
                ),
            )
            for chunk in chunks
        ]
        self._session.add_all(jobs)
        await self._session.flush()
        self._session.add_all(
            OutboxEvent(
                scope_kind=KnowledgeScopeKind.PLATFORM.value,
                tenant_id=None,
                event_type="search.index.requested",
                reference_type="search_index_job",
                reference_id=job.job_id,
                routing_key="milvus_index",
                idempotency_key=f"search.index.requested:{job.job_id}",
            )
            for job in jobs
        )

    # 1. 输入：调用方传入的 snapshot、request。
    # 2. 逻辑：验证输入和业务约束，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_index_request(
        *, snapshot: OfficialSnapshot, request: SourceIndexPlanningRequest
    ) -> None:
        if (
            request.scope_kind is not KnowledgeScopeKind.PLATFORM
            or request.tenant_id is not None
            or request.case_id is not None
            or request.attachment_id is not None
            or request.source_id != snapshot.source_id
            or request.source_version_id != snapshot.source_version_id
            or request.collection_family is not SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS
        ):
            raise OfficialSnapshotConflict("official_snapshot_index_request_invalid")

    # 1. 输入：调用方传入的 manifest、snapshot。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _manifest_proves_snapshot(
        manifest: SourceIndexManifest | None, snapshot: OfficialSnapshot
    ) -> bool:
        return bool(
            manifest
            and manifest.scope_kind == KnowledgeScopeKind.PLATFORM.value
            and manifest.tenant_id is None
            and manifest.collection_family == SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS.value
            and manifest.source_id == snapshot.source_id
            and manifest.source_version_id == snapshot.source_version_id
            and manifest.reconciliation_status == "complete"
            and manifest.proof_at is not None
            and manifest.expected_child_count > 0
            and manifest.searchable_verified_count == manifest.expected_child_count
        )

    # 1. 输入：调用方传入的 actor。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_reviewer(actor: AuthorizedActor) -> None:
        require_human_actor(actor)
        if HumanRole.COMPLIANCE_REVIEWER not in actor.roles or not has_base_permission(
            actor, Permission.OFFICIAL_SNAPSHOT_REVIEW
        ):
            raise AuthorizationDenied("compliance_reviewer_required")

    # 1. 输入：调用方传入的 self、state、event_type、actor_id、reason_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _event(
        self,
        state: OfficialSnapshotLifecycleState,
        event_type: str,
        actor_id: UUID | None,
        reason_code: str,
    ) -> None:
        self._session.add(
            OfficialSnapshotLifecycleEvent(
                snapshot_id=state.snapshot_id,
                event_number=state.version,
                event_type=event_type,
                approval_status=state.approval_status,
                activation_status=state.activation_status,
                actor_id=actor_id,
                reason_code=reason_code,
            )
        )


# 1. 输入：调用方传入的 snapshot、state。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialSnapshotRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _snapshot_ref(
    snapshot: OfficialSnapshot, state: OfficialSnapshotLifecycleState
) -> OfficialSnapshotRef:
    return OfficialSnapshotRef(
        snapshot_id=snapshot.snapshot_id,
        source_id=snapshot.source_id,
        source_version_id=snapshot.source_version_id,
        authority=snapshot.authority,
        jurisdiction=snapshot.jurisdiction,
        snapshot_version=snapshot.snapshot_version,
        effective_from=snapshot.effective_from,
        effective_to=snapshot.effective_to,
        approval_status=PolicyApprovalStatus(state.approval_status),
        activation_status=PolicyActivationStatus(state.activation_status),
        version=state.version,
    )
