"""Safe tenant-policy intake before human review and retrieval activation."""

from __future__ import annotations

from collections.abc import AsyncIterable
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.policy import (
    PolicyVersionLifecycleEvent,
    PolicyVersionLifecycleState,
    TenantPolicy,
    TenantPolicyProcessingJob,
    TenantPolicyUploadReservation,
    TenantPolicyVersion,
)
from apps.api.app.schemas.policies import TenantPolicyUploadRequest
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import (
    AuthorizationDenied,
    has_base_permission,
    require_human_actor,
)
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.attachment_object_service import (
    AttachmentObjectService,
    QuarantineAdmissionStore,
    policy_quarantine_object_key,
)
from apps.api.app.services.audit_service import AuditEvent, AuditService
from packages.schemas.attachment_types import ProcessingStage
from packages.schemas.policy_types import (
    PolicyActivationStatus,
    PolicyApplicability,
    PolicyApprovalStatus,
    PolicyVersionRef,
)


class PolicyUploadConflict(ValueError):
    """The policy upload cannot progress from its durable current state."""


@dataclass(frozen=True, slots=True)
class PolicyUploadLimits:
    """An approved, versioned limit projection. There is intentionally no fallback value."""

    max_file_bytes: int

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyUploadLimits 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __post_init__(self) -> None:
        if self.max_file_bytes <= 0:
            raise ValueError("max_file_bytes must be positive")


@dataclass(frozen=True, slots=True)
class _UploadResult:
    policy: PolicyVersionRef
    storage_key: str
    was_duplicate: bool


class TenantPolicyService:
    # 1. 输入：调用方传入的 self、session、object_service、object_store、limits。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantPolicyService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        *,
        session: AsyncSession,
        object_service: AttachmentObjectService,
        object_store: QuarantineAdmissionStore,
        limits: PolicyUploadLimits,
    ) -> None:
        self._session = session
        self._objects = object_service
        self._object_store = object_store
        self._limits = limits
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、tenant_id、request、stream。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantPolicyService 所属的业务约束。
    # 3. 输出：返回签名约定的 PolicyVersionRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def upload(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        request: TenantPolicyUploadRequest,
        stream: AsyncIterable[bytes],
    ) -> PolicyVersionRef:
        self._require_uploader(actor=actor, tenant_id=tenant_id)
        if request.declared_size_bytes > self._limits.max_file_bytes:
            raise PolicyUploadConflict("policy_file_size_limit_exceeded")
        reservation, duplicate = await self._reserve(tenant_id=tenant_id, request=request)
        if duplicate:
            result = await self._duplicate_result(reservation)
            await self._object_store.mark_upload_committed(key=result.storage_key)
            return result.policy
        reservation_id = reservation.upload_reservation_id
        try:
            stored = await self._objects.stream_to_quarantine_key(
                key=policy_quarantine_object_key(
                    tenant_id=tenant_id,
                    policy_id=reservation.policy_id,
                    source_version_id=reservation.source_version_id,
                ),
                content=stream,
                max_bytes=request.declared_size_bytes,
            )
        except BaseException:
            await self._mark_failed(reservation_id)
            raise
        await self._mark_stored(
            reservation_id=reservation_id,
            storage_key=stored.storage_key,
            actual_bytes=stored.byte_count,
        )
        try:
            result = await self._finalize_admission(
                actor=actor,
                tenant_id=tenant_id,
                reservation_id=reservation_id,
                content_hash=stored.sha256,
            )
        except BaseException:
            await self._mark_orphaned(reservation_id)
            raise
        await self._object_store.mark_upload_committed(key=result.storage_key)
        return result.policy

    # 1. 输入：调用方传入的 self、actor、tenant_id、legacy_document_id、client_request_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantPolicyService 所属的业务约束。
    # 3. 输出：返回签名约定的 PolicyVersionRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def request_legacy_reprocessing(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        legacy_document_id: UUID,
        client_request_id: UUID,
    ) -> PolicyVersionRef:
        self._require_uploader(actor=actor, tenant_id=tenant_id)
        _ = legacy_document_id, client_request_id
        raise PolicyUploadConflict("legacy_policy_reprocessing_not_migrated")

    # 1. 输入：调用方传入的 self、actor、tenant_id。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 TenantPolicyService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _require_uploader(self, *, actor: AuthorizedActor, tenant_id: UUID) -> None:
        require_human_actor(actor)
        if actor.tenant_id != tenant_id:
            raise AuthorizationDenied("Cross-tenant policy upload is forbidden")
        if not has_base_permission(actor, Permission.POLICY_UPLOAD):
            raise AuthorizationDenied("Policy upload permission is required")

    # 1. 输入：调用方传入的 self、tenant_id、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantPolicyService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[TenantPolicyUploadReservation, bool]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _reserve(
        self, *, tenant_id: UUID, request: TenantPolicyUploadRequest
    ) -> tuple[TenantPolicyUploadReservation, bool]:
        async with self._session.begin():
            reservation: TenantPolicyUploadReservation | None = await self._session.scalar(
                select(TenantPolicyUploadReservation)
                .where(
                    TenantPolicyUploadReservation.tenant_id == tenant_id,
                    TenantPolicyUploadReservation.client_request_id == str(request.client_request_id),
                )
                .with_for_update()
            )
            if reservation is not None:
                if reservation.status == "completed":
                    return reservation, True
                raise PolicyUploadConflict("policy_upload_in_progress")
            reservation = TenantPolicyUploadReservation(
                tenant_id=tenant_id,
                client_request_id=str(request.client_request_id),
                policy_id=uuid4(),
                source_id=uuid4(),
                source_version_id=uuid4(),
                title=request.title,
                product_area=request.applicability.product_area,
                jurisdiction=request.applicability.jurisdiction,
                effective_from=request.applicability.effective_from,
                effective_to=request.applicability.effective_to,
                submitted_mime_type=request.declared_content_type,
                reserved_bytes=request.declared_size_bytes,
            )
            self._session.add(reservation)
            await self._session.flush()
            return reservation, False

    # 1. 输入：调用方传入的 self、reservation_id、storage_key、actual_bytes。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 TenantPolicyService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _mark_stored(
        self, *, reservation_id: UUID, storage_key: str, actual_bytes: int
    ) -> None:
        async with self._session.begin():
            reservation = await self._session.get(
                TenantPolicyUploadReservation, reservation_id, with_for_update=True
            )
            if reservation is None or reservation.status != "reserved":
                raise PolicyUploadConflict("policy_upload_reservation_unavailable")
            reservation.storage_key = storage_key
            reservation.actual_bytes = actual_bytes
            reservation.status = "stored"

    # 1. 输入：调用方传入的 self、actor、tenant_id、reservation_id、content_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantPolicyService 所属的业务约束。
    # 3. 输出：返回签名约定的 _UploadResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _finalize_admission(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        reservation_id: UUID,
        content_hash: str,
    ) -> _UploadResult:
        async with self._session.begin():
            reservation = await self._session.get(
                TenantPolicyUploadReservation, reservation_id, with_for_update=True
            )
            if (
                reservation is None
                or reservation.status != "stored"
                or reservation.storage_key is None
                or reservation.actual_bytes is None
            ):
                raise PolicyUploadConflict("stored_policy_upload_reservation_unavailable")
            source = EvidenceSource(
                source_id=reservation.source_id,
                tenant_id=tenant_id,
                case_id=None,
                source_kind="tenant_policy",
                source_role="policy",
                created_by_type=actor.actor_type.value,
                created_by_id=actor.user_id,
            )
            source_version = EvidenceSourceVersion(
                source_version_id=reservation.source_version_id,
                source_id=reservation.source_id,
                tenant_id=tenant_id,
                version_number=1,
                raw_storage_ref=reservation.storage_key,
                submitted_mime_type=reservation.submitted_mime_type,
                original_checksum=content_hash,
                processing_status="uploaded",
            )
            policy = TenantPolicy(
                policy_id=reservation.policy_id,
                tenant_id=tenant_id,
                title=reservation.title,
                product_area=reservation.product_area,
                jurisdiction=reservation.jurisdiction,
                lifecycle_status="active",
                created_by=actor.user_id,
                version=1,
            )
            version = TenantPolicyVersion(
                tenant_id=tenant_id,
                policy_id=reservation.policy_id,
                source_id=reservation.source_id,
                source_version_id=reservation.source_version_id,
                version_number=1,
                effective_from=reservation.effective_from,
                effective_to=reservation.effective_to,
                approval_status=PolicyApprovalStatus.NOT_SUBMITTED.value,
                activation_status=PolicyActivationStatus.PROCESSING.value,
                content_hash=content_hash,
            )
            processing_job = TenantPolicyProcessingJob(
                tenant_id=tenant_id,
                policy_id=reservation.policy_id,
                source_id=reservation.source_id,
                source_version_id=reservation.source_version_id,
                current_stage=ProcessingStage.MALWARE_SCAN.value,
            )
            self._session.add(source)
            await self._session.flush()
            self._session.add(source_version)
            await self._session.flush()
            self._session.add(policy)
            await self._session.flush()
            self._session.add(version)
            await self._session.flush()
            lifecycle_state = PolicyVersionLifecycleState(
                policy_version_id=version.policy_version_id,
                tenant_id=tenant_id,
                policy_id=policy.policy_id,
                source_version_id=reservation.source_version_id,
                approval_status=PolicyApprovalStatus.NOT_SUBMITTED.value,
                activation_status=PolicyActivationStatus.PROCESSING.value,
            )
            self._session.add_all(
                (
                    lifecycle_state,
                    PolicyVersionLifecycleEvent(
                        policy_version_id=version.policy_version_id,
                        event_number=1,
                        event_type="admitted",
                        approval_status=lifecycle_state.approval_status,
                        activation_status=lifecycle_state.activation_status,
                        actor_id=actor.user_id,
                        reason_code="policy_upload_admitted",
                    ),
                )
            )
            policy.pending_policy_version_id = version.policy_version_id
            self._session.add(processing_job)
            await self._session.flush()
            self._session.add(
                OutboxEvent(
                    tenant_id=tenant_id,
                    event_type="policy.processing.requested",
                    reference_type="tenant_policy_processing_job",
                    reference_id=processing_job.processing_job_id,
                    routing_key="policy_processing",
                    idempotency_key=f"policy.processing.requested:{processing_job.processing_job_id}",
                )
            )
            reservation.processing_job_id = processing_job.processing_job_id
            reservation.status = "completed"
            policy_ref = _policy_ref(policy=policy, version=version, state=lifecycle_state)
            await self._audit.record(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor=actor,
                    action="policy.upload_admitted",
                    object_type="tenant_policy",
                    object_id=str(policy.policy_id),
                    data_classification="policy_metadata",
                    before_summary=None,
                    after_summary={
                        "policy_version_id": str(version.policy_version_id),
                        "declared_bytes": reservation.reserved_bytes,
                        "processing_status": version.activation_status,
                    },
                    metadata={"client_request_id": reservation.client_request_id},
                    request_id=actor.correlation_id,
                )
            )
            await self._session.flush()
            return _UploadResult(
                policy=policy_ref,
                storage_key=reservation.storage_key,
                was_duplicate=False,
            )

    # 1. 输入：调用方传入的 self、reservation。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantPolicyService 所属的业务约束。
    # 3. 输出：返回签名约定的 _UploadResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _duplicate_result(self, reservation: TenantPolicyUploadReservation) -> _UploadResult:
        version: TenantPolicyVersion | None = await self._session.scalar(
            select(TenantPolicyVersion).where(
                TenantPolicyVersion.tenant_id == reservation.tenant_id,
                TenantPolicyVersion.policy_id == reservation.policy_id,
                TenantPolicyVersion.source_version_id == reservation.source_version_id,
            )
        )
        policy: TenantPolicy | None = await self._session.scalar(
            select(TenantPolicy).where(
                TenantPolicy.tenant_id == reservation.tenant_id,
                TenantPolicy.policy_id == reservation.policy_id,
            )
        )
        if reservation.storage_key is None or policy is None or version is None:
            raise PolicyUploadConflict("completed_policy_upload_is_incomplete")
        state: PolicyVersionLifecycleState | None = await self._session.get(
            PolicyVersionLifecycleState, version.policy_version_id
        )
        if state is None:
            raise PolicyUploadConflict("completed_policy_upload_lifecycle_is_incomplete")
        return _UploadResult(
            policy=_policy_ref(policy=policy, version=version, state=state),
            storage_key=reservation.storage_key,
            was_duplicate=True,
        )

    # 1. 输入：调用方传入的 self、reservation_id。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 TenantPolicyService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _mark_failed(self, reservation_id: UUID) -> None:
        async with self._session.begin():
            reservation = await self._session.get(
                TenantPolicyUploadReservation, reservation_id, with_for_update=True
            )
            if reservation is not None and reservation.status == "reserved":
                reservation.status = "failed"
                reservation.failure_code = "stream_failed"

    # 1. 输入：调用方传入的 self、reservation_id。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 TenantPolicyService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _mark_orphaned(self, reservation_id: UUID) -> None:
        async with self._session.begin():
            reservation = await self._session.get(
                TenantPolicyUploadReservation, reservation_id, with_for_update=True
            )
            if reservation is not None and reservation.status == "stored":
                reservation.status = "orphaned"
                reservation.failure_code = "admission_transaction_failed"


# 1. 输入：调用方传入的 policy、version、state。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 PolicyVersionRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _policy_ref(
    *,
    policy: TenantPolicy,
    version: TenantPolicyVersion,
    state: PolicyVersionLifecycleState,
) -> PolicyVersionRef:
    return PolicyVersionRef(
        policy_id=policy.policy_id,
        source_id=version.source_id,
        source_version_id=version.source_version_id,
        approval_status=PolicyApprovalStatus(state.approval_status),
        activation_status=PolicyActivationStatus(state.activation_status),
        applicability=PolicyApplicability(
            product_area=policy.product_area,
            jurisdiction=policy.jurisdiction,
            effective_from=version.effective_from,
            effective_to=version.effective_to,
        ),
        version=version.version_number,
    )
