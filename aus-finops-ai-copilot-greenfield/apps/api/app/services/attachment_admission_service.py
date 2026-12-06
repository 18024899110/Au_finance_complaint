"""Authorize, reserve, and durably admit one streamed Case attachment."""
from __future__ import annotations

from collections.abc import AsyncIterable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.attachments.limits import resolve_attachment_limits
from apps.api.app.models.attachment import (
    AttachmentProcessingJob,
    AttachmentUploadReservation,
    CaseAttachment,
)
from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.repositories.attachment_repository import AttachmentRepository
from apps.api.app.security.authorization import ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import require_human_actor
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.attachment_object_service import (
    AttachmentObjectService,
    QuarantineAdmissionStore,
)
from apps.api.app.services.audit_service import AuditEvent, AuditService
from packages.schemas.attachment_types import AttachmentLimits, ProcessingStage


class AttachmentAuthorization(Protocol):
    # 1. 输入：调用方传入的 self、actor、permission、resource。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 AttachmentAuthorization 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def require(
        self, actor: AuthorizedActor, permission: Permission, resource: ResourceRef
    ) -> None: ...


class AttachmentLimitExceeded(ValueError):
    """The requested upload would exceed a deterministic active Case limit."""


class AttachmentUploadInProgress(RuntimeError):
    """The client request ID belongs to an unfinished durable upload reservation."""


@dataclass(frozen=True, slots=True)
class AttachmentUploadRequest:
    case_id: UUID
    client_request_id: str
    declared_bytes: int
    submitted_mime_type: str | None
    content: AsyncIterable[bytes]
    tenant_limits: AttachmentLimits | None = None


@dataclass(frozen=True, slots=True)
class AttachmentAdmissionResult:
    attachment_id: UUID
    source_id: UUID
    source_version_id: UUID
    processing_job_id: UUID
    storage_key: str
    was_duplicate: bool


class AttachmentAdmissionService:
    """Keeps PostgreSQL admission truth separate from opaque object storage bytes."""

    # 1. 输入：调用方传入的 self、session、authorization、object_service、object_store。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentAdmissionService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        *,
        session: AsyncSession,
        authorization: AttachmentAuthorization,
        object_service: AttachmentObjectService,
        object_store: QuarantineAdmissionStore,
    ) -> None:
        self._session = session
        self._authorization = authorization
        self._objects = object_service
        self._object_store = object_store
        self._repository = AttachmentRepository(session)
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentAdmissionService 所属的业务约束。
    # 3. 输出：返回签名约定的 AttachmentAdmissionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def begin_upload(
        self, *, actor: AuthorizedActor, request: AttachmentUploadRequest
    ) -> AttachmentAdmissionResult:
        require_human_actor(actor)
        if actor.tenant_id is None or not request.client_request_id.strip():
            raise ValueError("tenant and client_request_id are required")
        if request.declared_bytes <= 0:
            raise AttachmentLimitExceeded("declared upload size must be positive")
        reservation, duplicate = await self._reserve(actor=actor, request=request)
        if duplicate:
            result = self._result_from_reservation(reservation, was_duplicate=True)
            await self._object_store.mark_upload_committed(key=result.storage_key)
            return result

        reservation_id = reservation.upload_reservation_id
        try:
            stored = await self._objects.stream_to_quarantine(
                tenant_id=actor.tenant_id,
                case_id=request.case_id,
                attachment_id=reservation.attachment_id,
                source_version_id=reservation.source_version_id,
                content=request.content,
                max_bytes=request.declared_bytes,
            )
        except BaseException:
            await self._mark_failed(reservation_id)
            raise

        await self._mark_stored(reservation_id, stored.storage_key, stored.byte_count)
        try:
            result = await self._finalize_admission(
                actor=actor,
                reservation_id=reservation_id,
                submitted_mime_type=request.submitted_mime_type,
                checksum=stored.sha256,
            )
        except BaseException:
            await self._mark_orphaned(reservation_id)
            raise
        await self._object_store.mark_upload_committed(key=result.storage_key)
        return result

    # 1. 输入：调用方传入的 self、actor、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentAdmissionService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[AttachmentUploadReservation, bool]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _reserve(
        self, *, actor: AuthorizedActor, request: AttachmentUploadRequest
    ) -> tuple[AttachmentUploadReservation, bool]:
        limits = resolve_attachment_limits(tenant_candidate=request.tenant_limits)
        if request.declared_bytes > limits.max_file_bytes:
            raise AttachmentLimitExceeded("file byte limit would be exceeded")
        async with self._session.begin():
            budget = await self._repository.lock_case_attachment_budget(
                tenant_id=actor.tenant_id,
                case_id=request.case_id,
            )
            await self._authorization.require(
                actor,
                Permission.ATTACHMENT_UPLOAD,
                ResourceRef(ResourceType.CASE, request.case_id),
            )
            existing = await self._repository.get_reservation_by_client_request(
                tenant_id=actor.tenant_id,
                case_id=request.case_id,
                client_request_id=request.client_request_id,
                lock=True,
            )
            if existing is not None:
                if existing.status == "completed":
                    return existing, True
                raise AttachmentUploadInProgress("An upload with this client request ID is unfinished")
            if budget.attachment_count >= limits.max_files_per_case:
                raise AttachmentLimitExceeded("case attachment count limit would be exceeded")
            if budget.total_bytes + request.declared_bytes > limits.max_case_bytes:
                raise AttachmentLimitExceeded("case byte limit would be exceeded")
            reservation = AttachmentUploadReservation(
                tenant_id=actor.tenant_id,
                case_id=request.case_id,
                client_request_id=request.client_request_id,
                attachment_id=uuid4(),
                source_id=uuid4(),
                source_version_id=uuid4(),
                reserved_bytes=request.declared_bytes,
            )
            self._session.add(reservation)
            await self._session.flush()
            return reservation, False

    # 1. 输入：调用方传入的 self、reservation_id、storage_key、actual_bytes。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 AttachmentAdmissionService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _mark_stored(
        self, reservation_id: UUID, storage_key: str, actual_bytes: int
    ) -> None:
        async with self._session.begin():
            reservation = await self._session.get(
                AttachmentUploadReservation, reservation_id, with_for_update=True
            )
            if reservation is None or reservation.status != "reserved":
                raise AttachmentUploadInProgress("Upload reservation is no longer available")
            reservation.storage_key = storage_key
            reservation.actual_bytes = actual_bytes
            reservation.status = "stored"

    # 1. 输入：调用方传入的 self、actor、reservation_id、submitted_mime_type、checksum。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentAdmissionService 所属的业务约束。
    # 3. 输出：返回签名约定的 AttachmentAdmissionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _finalize_admission(
        self,
        *,
        actor: AuthorizedActor,
        reservation_id: UUID,
        submitted_mime_type: str | None,
        checksum: str,
    ) -> AttachmentAdmissionResult:
        async with self._session.begin():
            reservation = await self._session.get(
                AttachmentUploadReservation, reservation_id, with_for_update=True
            )
            if (
                reservation is None
                or reservation.status != "stored"
                or reservation.storage_key is None
                or reservation.actual_bytes is None
            ):
                raise AttachmentUploadInProgress("Stored upload reservation is unavailable")
            await self._repository.lock_case_attachment_budget(
                tenant_id=actor.tenant_id,
                case_id=reservation.case_id,
            )
            source = EvidenceSource(
                source_id=reservation.source_id,
                tenant_id=actor.tenant_id,
                case_id=reservation.case_id,
                source_kind="attachment",
                source_role="attachment",
                created_by_type=actor.actor_type.value,
                created_by_id=actor.user_id,
            )
            source_version = EvidenceSourceVersion(
                source_version_id=reservation.source_version_id,
                source_id=reservation.source_id,
                tenant_id=actor.tenant_id,
                version_number=1,
                raw_storage_ref=reservation.storage_key,
                submitted_mime_type=submitted_mime_type,
                original_checksum=checksum,
                processing_status="uploaded",
            )
            attachment = CaseAttachment(
                attachment_id=reservation.attachment_id,
                tenant_id=actor.tenant_id,
                case_id=reservation.case_id,
                source_id=reservation.source_id,
                pending_source_version_id=reservation.source_version_id,
                processing_status="uploaded",
                authoritative_bytes=reservation.actual_bytes,
                client_request_id=reservation.client_request_id,
            )
            processing_job = AttachmentProcessingJob(
                tenant_id=actor.tenant_id,
                case_id=reservation.case_id,
                attachment_id=reservation.attachment_id,
                source_id=reservation.source_id,
                source_version_id=reservation.source_version_id,
                current_stage=ProcessingStage.MALWARE_SCAN.value,
            )
            self._session.add(source)
            await self._session.flush()
            self._session.add(source_version)
            await self._session.flush()
            self._session.add(attachment)
            await self._session.flush()
            self._session.add(processing_job)
            await self._session.flush()
            self._session.add(
                OutboxEvent(
                    tenant_id=actor.tenant_id,
                    event_type="attachment.processing.requested",
                    reference_type="attachment_processing_job",
                    reference_id=processing_job.processing_job_id,
                    routing_key="attachment_processing",
                    idempotency_key=f"attachment.processing.requested:{processing_job.processing_job_id}",
                )
            )
            reservation.processing_job_id = processing_job.processing_job_id
            reservation.status = "completed"
            await self._audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor,
                    action="attachment.upload_admitted",
                    object_type="case_attachment",
                    object_id=str(attachment.attachment_id),
                    data_classification="case_metadata",
                    before_summary=None,
                    after_summary={
                        "source_version_id": str(source_version.source_version_id),
                        "byte_count": reservation.actual_bytes,
                        "processing_status": attachment.processing_status,
                    },
                    metadata={"client_request_id": reservation.client_request_id},
                    request_id=actor.correlation_id,
                )
            )
            await self._session.flush()
            return AttachmentAdmissionResult(
                attachment_id=attachment.attachment_id,
                source_id=source.source_id,
                source_version_id=source_version.source_version_id,
                processing_job_id=processing_job.processing_job_id,
                storage_key=reservation.storage_key,
                was_duplicate=False,
            )

    # 1. 输入：调用方传入的 self、reservation_id。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 AttachmentAdmissionService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _mark_failed(self, reservation_id: UUID) -> None:
        async with self._session.begin():
            reservation = await self._session.get(
                AttachmentUploadReservation, reservation_id, with_for_update=True
            )
            if reservation is not None and reservation.status == "reserved":
                reservation.status = "failed"
                reservation.failure_code = "stream_failed"

    # 1. 输入：调用方传入的 self、reservation_id。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 AttachmentAdmissionService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _mark_orphaned(self, reservation_id: UUID) -> None:
        async with self._session.begin():
            reservation = await self._session.get(
                AttachmentUploadReservation, reservation_id, with_for_update=True
            )
            if reservation is not None and reservation.status == "stored":
                reservation.status = "orphaned"
                reservation.failure_code = "admission_transaction_failed"

    # 1. 输入：调用方传入的 reservation、was_duplicate。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentAdmissionService 所属的业务约束。
    # 3. 输出：返回签名约定的 AttachmentAdmissionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _result_from_reservation(
        reservation: AttachmentUploadReservation, *, was_duplicate: bool
    ) -> AttachmentAdmissionResult:
        if reservation.storage_key is None or reservation.processing_job_id is None:
            raise AttachmentUploadInProgress("Completed upload is missing durable references")
        return AttachmentAdmissionResult(
            attachment_id=reservation.attachment_id,
            source_id=reservation.source_id,
            source_version_id=reservation.source_version_id,
            processing_job_id=reservation.processing_job_id,
            storage_key=reservation.storage_key,
            was_duplicate=was_duplicate,
        )
