"""Four-eyes release of human-reviewable attachment quarantine findings."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.attachment import (
    AttachmentProcessingJob,
    AttachmentQuarantineReview,
    AttachmentSafetyFinding,
    CaseAttachment,
)
from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.security import ApprovalPurpose, ApprovalRequest, Decision
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied, require_human_actor
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.four_eyes_approval_service import FourEyesApprovalService
from packages.schemas.attachment_types import ProcessingStage, QuarantineReviewability


class AttachmentQuarantineConflict(ValueError):
    """A release attempt cannot safely transition the quarantined source."""


class AttachmentQuarantineAuthorization(Protocol):
    # 1. 输入：调用方传入的 self、actor、permission、resource。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 AttachmentQuarantineAuthorization 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def require(
        self, actor: AuthorizedActor, permission: Permission, resource: ResourceRef
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class QuarantineReleaseRequest:
    source_version_id: UUID
    safe_preview_view_proof: str
    signed_reason: str
    expires_at: datetime


class AttachmentQuarantineService:
    # 1. 输入：调用方传入的 self、session、authorization。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentQuarantineService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, *, session: AsyncSession, authorization: AttachmentQuarantineAuthorization) -> None:
        self._session = session
        self._authorization = authorization
        self._approvals = FourEyesApprovalService(session, SecurityRepository(session))

    # 1. 输入：调用方传入的 self、actor、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentQuarantineService 所属的业务约束。
    # 3. 输出：返回签名约定的 ApprovalRequest；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def request_release(
        self, *, actor: AuthorizedActor, request: QuarantineReleaseRequest
    ) -> ApprovalRequest:
        require_human_actor(actor)
        self._validate_request(request)
        async with self._session.begin():
            source, source_version, finding = await self._lock_reviewable_source(
                tenant_id=actor.tenant_id,
                source_version_id=request.source_version_id,
            )
            if source.case_id is None:
                raise AttachmentQuarantineConflict("attachment source is not Case scoped")
            await self._require_case_permission(
                actor=actor,
                case_id=source.case_id,
                permission=Permission.ATTACHMENT_QUARANTINE_REQUEST_RELEASE,
            )
            return await self._approvals.propose(
                actor=actor,
                purpose=ApprovalPurpose.ATTACHMENT_QUARANTINE_RELEASE,
                target_type="attachment_source_version",
                target_id=source_version.source_version_id,
                target_version=source.version,
                target_hash=request.safe_preview_view_proof,
                expires_at=request.expires_at,
            )

    # 1. 输入：调用方传入的 self、actor、approval_request_id、decision、safe_preview_view_proof、signed_reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentQuarantineService 所属的业务约束。
    # 3. 输出：返回签名约定的 ApprovalRequest；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decide_release(
        self,
        *,
        actor: AuthorizedActor,
        approval_request_id: UUID,
        decision: Decision,
        safe_preview_view_proof: str,
        signed_reason: str,
    ) -> ApprovalRequest:
        require_human_actor(actor)
        if not safe_preview_view_proof.strip() or not signed_reason.strip():
            raise AttachmentQuarantineConflict("preview proof and signed reason are required")
        async with self._session.begin():
            approval = await self._session.scalar(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.request_id == approval_request_id,
                    ApprovalRequest.tenant_id == actor.tenant_id,
                )
                .with_for_update()
            )
            if (
                approval is None
                or approval.purpose != ApprovalPurpose.ATTACHMENT_QUARANTINE_RELEASE.value
                or approval.target_type != "attachment_source_version"
                or approval.target_hash != safe_preview_view_proof
            ):
                raise AttachmentQuarantineConflict("approval request does not match the safe preview")
            source, source_version, finding = await self._lock_reviewable_source(
                tenant_id=actor.tenant_id,
                source_version_id=approval.target_id,
            )
            if source.case_id is None:
                raise AttachmentQuarantineConflict("attachment source is not Case scoped")
            await self._require_case_permission(
                actor=actor,
                case_id=source.case_id,
                permission=Permission.ATTACHMENT_QUARANTINE_REVIEW,
            )
            decided = await self._approvals.decide(
                actor=actor,
                request_id=approval.request_id,
                decision=decision,
                reason=signed_reason,
            )
            if decision is Decision.REJECT:
                return decided
            await self._restart_scanning(
                approval=decided,
                source=source,
                source_version=source_version,
                finding=finding,
                reviewer=actor,
                safe_preview_view_proof=safe_preview_view_proof,
                signed_reason=signed_reason,
            )
            return decided

    # 1. 输入：调用方传入的 self、tenant_id、source_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentQuarantineService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[EvidenceSource, EvidenceSourceVersion, AttachmentSafetyFinding]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lock_reviewable_source(
        self, *, tenant_id: UUID, source_version_id: UUID
    ) -> tuple[EvidenceSource, EvidenceSourceVersion, AttachmentSafetyFinding]:
        source_version = await self._session.scalar(
            select(EvidenceSourceVersion)
            .where(
                EvidenceSourceVersion.tenant_id == tenant_id,
                EvidenceSourceVersion.source_version_id == source_version_id,
            )
            .with_for_update()
        )
        if source_version is None:
            raise AttachmentQuarantineConflict("source version is unavailable")
        source = await self._session.scalar(
            select(EvidenceSource)
            .where(EvidenceSource.tenant_id == tenant_id, EvidenceSource.source_id == source_version.source_id)
            .with_for_update()
        )
        finding = await self._session.scalar(
            select(AttachmentSafetyFinding)
            .where(
                AttachmentSafetyFinding.tenant_id == tenant_id,
                AttachmentSafetyFinding.source_version_id == source_version_id,
                AttachmentSafetyFinding.reviewability == QuarantineReviewability.HUMAN_REVIEWABLE.value,
            )
            .order_by(AttachmentSafetyFinding.created_at, AttachmentSafetyFinding.finding_id)
            .with_for_update()
        )
        if source is None or source.case_id is None or finding is None:
            raise AttachmentQuarantineConflict("source is not human-reviewable quarantine")
        return source, source_version, finding

    # 1. 输入：调用方传入的 self、approval、source、source_version、finding、reviewer、safe_preview_view_proof、signed_reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AttachmentQuarantineService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _restart_scanning(
        self,
        *,
        approval: ApprovalRequest,
        source: EvidenceSource,
        source_version: EvidenceSourceVersion,
        finding: AttachmentSafetyFinding,
        reviewer: AuthorizedActor,
        safe_preview_view_proof: str,
        signed_reason: str,
    ) -> None:
        attachment = await self._session.scalar(
            select(CaseAttachment)
            .where(
                CaseAttachment.tenant_id == reviewer.tenant_id,
                CaseAttachment.case_id == source.case_id,
                CaseAttachment.source_id == source.source_id,
            )
            .with_for_update()
        )
        job = await self._session.scalar(
            select(AttachmentProcessingJob)
            .where(
                AttachmentProcessingJob.tenant_id == reviewer.tenant_id,
                AttachmentProcessingJob.source_version_id == source_version.source_version_id,
            )
            .with_for_update()
        )
        if attachment is None or job is None or job.status not in {"failed", "cancelled"}:
            raise AttachmentQuarantineConflict("source cannot restart scanning")
        if approval.proposed_by == reviewer.user_id:
            raise AuthorizationDenied("requester cannot approve the quarantine release")
        self._session.add(
            AttachmentQuarantineReview(
                approval_request_id=approval.request_id,
                source_version_id=source_version.source_version_id,
                requester_id=approval.proposed_by,
                reviewer_id=reviewer.user_id,
                disposition="release_approved",
                signed_reason=signed_reason,
                safe_preview_view_proof=safe_preview_view_proof,
            )
        )
        source_version.processing_status = "scanning"
        attachment.processing_status = "scanning"
        attachment.warning_codes = sorted({*attachment.warning_codes, finding.finding_type})
        job.current_stage = ProcessingStage.MALWARE_SCAN.value
        job.status = "retry_pending"
        job.cancel_requested = False
        job.error_code = None
        job.lease_owner = None
        job.lease_token = None
        job.lease_expires_at = None
        job.heartbeat_at = None
        job.available_at = datetime.now(UTC)
        job.version += 1
        self._session.add(
            OutboxEvent(
                tenant_id=reviewer.tenant_id,
                event_type="attachment.processing.retry.requested",
                reference_type="attachment_processing_job",
                reference_id=job.processing_job_id,
                routing_key="attachment_processing",
                idempotency_key=(
                    f"attachment.processing.retry.requested:{job.processing_job_id}:{job.version}"
                ),
            )
        )

    # 1. 输入：调用方传入的 self、actor、case_id、permission。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 AttachmentQuarantineService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _require_case_permission(
        self, *, actor: AuthorizedActor, case_id: UUID, permission: Permission
    ) -> None:
        await self._authorization.require(actor, permission, ResourceRef(ResourceType.CASE, case_id))

    # 1. 输入：调用方传入的 request。
    # 2. 逻辑：验证输入和业务约束，并遵守 AttachmentQuarantineService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_request(request: QuarantineReleaseRequest) -> None:
        if not request.safe_preview_view_proof.strip() or not request.signed_reason.strip():
            raise AttachmentQuarantineConflict("preview proof and signed reason are required")
