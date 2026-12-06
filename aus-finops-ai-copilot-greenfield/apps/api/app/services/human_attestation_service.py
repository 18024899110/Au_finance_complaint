"""Controlled, independently reviewed Human Attestations for Evidence."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.evidence import (
    EvidenceEvent,
    EvidenceItem,
    EvidenceRelation,
    EvidenceSource,
    EvidenceSourceVersion,
    EvidenceSourceViewReceipt,
    HumanAttestation,
)
from apps.api.app.security.authorization import ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied, require_human_actor
from apps.api.app.security.types import AuthorizedActor, HumanRole, ResourceType
from apps.api.app.services.audit_service import AuditEvent, AuditService


class HumanAttestationAuthorization(Protocol):
    # 1. 输入：调用方传入的 self、actor、permission、resource。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 HumanAttestationAuthorization 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def require(
        self, actor: AuthorizedActor, permission: Permission, resource: ResourceRef
    ) -> None: ...


class HumanAttestationConflict(ValueError):
    """An attestation cannot be safely recorded against the requested Evidence."""


@dataclass(frozen=True, slots=True)
class HumanAttestationRequest:
    target_evidence_id: UUID
    source_view_receipt_id: UUID
    external_system_category: str
    external_reference: str
    signed_statement: str
    signed_reason: str


@dataclass(frozen=True, slots=True)
class HumanAttestationResult:
    attestation_id: UUID
    attestation_evidence_id: UUID


class HumanAttestationService:
    """Record independent external verification without modifying the asserted Evidence."""

    # 1. 输入：调用方传入的 self、session、authorization。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HumanAttestationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, *, session: AsyncSession, authorization: HumanAttestationAuthorization) -> None:
        self._session = session
        self._authorization = authorization
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、source_version_id。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 HumanAttestationService 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceSourceViewReceipt；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def record_source_version_view(
        self, *, actor: AuthorizedActor, source_version_id: UUID
    ) -> EvidenceSourceViewReceipt:
        self._require_reviewer(actor)
        async with self._session.begin():
            source, version = await self._load_source_version(
                tenant_id=actor.tenant_id, source_version_id=source_version_id
            )
            assert source.case_id is not None
            await self._require_case_permission(
                actor=actor, case_id=source.case_id, permission=Permission.EVIDENCE_READ
            )
            receipt = EvidenceSourceViewReceipt(
                tenant_id=actor.tenant_id,
                case_id=source.case_id,
                source_id=source.source_id,
                source_version_id=version.source_version_id,
                viewer_id=actor.user_id,
            )
            self._session.add(receipt)
            await self._session.flush()
            await self._audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor,
                    action="evidence.source_version_viewed",
                    object_type="evidence_source_version",
                    object_id=str(version.source_version_id),
                    data_classification="case_metadata",
                    before_summary=None,
                    after_summary={"receipt_id": str(receipt.source_view_receipt_id)},
                    metadata={"case_id": str(source.case_id)},
                )
            )
            return receipt

    # 1. 输入：调用方传入的 self、actor、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HumanAttestationService 所属的业务约束。
    # 3. 输出：返回签名约定的 HumanAttestationResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def attest(
        self, *, actor: AuthorizedActor, request: HumanAttestationRequest
    ) -> HumanAttestationResult:
        self._require_reviewer(actor)
        self._validate_request(request)
        async with self._session.begin():
            target = await self._session.scalar(
                select(EvidenceItem)
                .where(
                    EvidenceItem.tenant_id == actor.tenant_id,
                    EvidenceItem.evidence_id == request.target_evidence_id,
                    EvidenceItem.lifecycle_status == "active",
                )
                .with_for_update()
            )
            if target is None:
                raise HumanAttestationConflict("Target Evidence is not active in the tenant")
            source, _ = await self._load_source_version(
                tenant_id=actor.tenant_id, source_version_id=target.source_version_id
            )
            if source.case_id != target.case_id:
                raise HumanAttestationConflict("Target Evidence source is outside the Case")
            if target.created_by_id == actor.user_id or source.created_by_id == actor.user_id:
                raise AuthorizationDenied("A reviewer cannot attest their own assertion")
            await self._require_case_permission(
                actor=actor, case_id=target.case_id, permission=Permission.EVIDENCE_ATTEST
            )
            receipt = await self._session.scalar(
                select(EvidenceSourceViewReceipt)
                .where(
                    EvidenceSourceViewReceipt.source_view_receipt_id == request.source_view_receipt_id,
                    EvidenceSourceViewReceipt.tenant_id == actor.tenant_id,
                    EvidenceSourceViewReceipt.case_id == target.case_id,
                    EvidenceSourceViewReceipt.source_id == target.source_id,
                    EvidenceSourceViewReceipt.source_version_id == target.source_version_id,
                    EvidenceSourceViewReceipt.viewer_id == actor.user_id,
                )
                .with_for_update()
            )
            if receipt is None:
                raise HumanAttestationConflict("Exact source-view receipt is required")
            duplicate = await self._session.scalar(
                select(HumanAttestation.attestation_id)
                .where(
                    HumanAttestation.tenant_id == actor.tenant_id,
                    HumanAttestation.case_id == target.case_id,
                    HumanAttestation.target_evidence_id == target.evidence_id,
                    HumanAttestation.attester_id == actor.user_id,
                )
                .with_for_update()
            )
            if duplicate is not None:
                raise HumanAttestationConflict("Reviewer has already attested this Evidence")
            result = await self._append_attestation(
                actor=actor, target=target, receipt=receipt, request=request
            )
            return result

    # 1. 输入：调用方传入的 self、actor、target、receipt、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HumanAttestationService 所属的业务约束。
    # 3. 输出：返回签名约定的 HumanAttestationResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _append_attestation(
        self,
        *,
        actor: AuthorizedActor,
        target: EvidenceItem,
        receipt: EvidenceSourceViewReceipt,
        request: HumanAttestationRequest,
    ) -> HumanAttestationResult:
        source = EvidenceSource(
            tenant_id=actor.tenant_id,
            case_id=target.case_id,
            source_kind="human_attestation",
            source_role="structured_system",
            created_by_type=actor.actor_type.value,
            created_by_id=actor.user_id,
        )
        self._session.add(source)
        await self._session.flush()
        version = EvidenceSourceVersion(
            tenant_id=actor.tenant_id,
            source_id=source.source_id,
            version_number=1,
            processing_status="ready",
        )
        self._session.add(version)
        await self._session.flush()
        source.current_source_version_id = version.source_version_id
        item = EvidenceItem(
            tenant_id=actor.tenant_id,
            case_id=target.case_id,
            source_id=source.source_id,
            source_version_id=version.source_version_id,
            statement=request.signed_statement,
            claim_type="fact_claim",
            verification_status="verified",
            extraction_quality=None,
            materiality=target.materiality,
            locator={"external_system_category": request.external_system_category},
            created_by_type=actor.actor_type.value,
            created_by_id=actor.user_id,
            content_hash=hashlib.sha256(request.signed_statement.encode("utf-8")).hexdigest(),
        )
        self._session.add(item)
        await self._session.flush()
        attestation = HumanAttestation(
            tenant_id=actor.tenant_id,
            case_id=target.case_id,
            target_evidence_id=target.evidence_id,
            attestation_evidence_id=item.evidence_id,
            source_view_receipt_id=receipt.source_view_receipt_id,
            attester_id=actor.user_id,
            external_system_category=request.external_system_category,
            external_reference=request.external_reference,
            signed_statement=request.signed_statement,
            signed_reason=request.signed_reason,
        )
        self._session.add_all(
            (
                attestation,
                EvidenceRelation(
                    tenant_id=actor.tenant_id,
                    case_id=target.case_id,
                    from_evidence_id=item.evidence_id,
                    to_evidence_id=target.evidence_id,
                    relation_type="supports",
                    reason_code="human_attestation",
                    created_by_type=actor.actor_type.value,
                    created_by_id=actor.user_id,
                ),
                EvidenceEvent(
                    tenant_id=actor.tenant_id,
                    case_id=target.case_id,
                    evidence_id=item.evidence_id,
                    event_type="attested",
                    reason_code="external_manual_verification",
                    created_by_type=actor.actor_type.value,
                    created_by_id=actor.user_id,
                ),
            )
        )
        try:
            await self._session.flush()
        except IntegrityError as error:
            raise HumanAttestationConflict("Reviewer has already attested this Evidence") from error
        await self._audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                actor=actor,
                action="evidence.human_attested",
                object_type="human_attestation",
                object_id=str(attestation.attestation_id),
                data_classification="case_metadata",
                before_summary=None,
                after_summary={"target_evidence_id": str(target.evidence_id)},
                metadata={
                    "source_view_receipt_id": str(receipt.source_view_receipt_id),
                    "external_system_category": request.external_system_category,
                },
            )
        )
        return HumanAttestationResult(
            attestation_id=attestation.attestation_id, attestation_evidence_id=item.evidence_id
        )

    # 1. 输入：调用方传入的 self、tenant_id、source_version_id。
    # 2. 逻辑：加载持久化或外部数据，并遵守 HumanAttestationService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[EvidenceSource, EvidenceSourceVersion]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_source_version(
        self, *, tenant_id: UUID, source_version_id: UUID
    ) -> tuple[EvidenceSource, EvidenceSourceVersion]:
        version = await self._session.scalar(
            select(EvidenceSourceVersion)
            .where(
                EvidenceSourceVersion.tenant_id == tenant_id,
                EvidenceSourceVersion.source_version_id == source_version_id,
            )
            .with_for_update()
        )
        if version is None:
            raise HumanAttestationConflict("Evidence source version is unavailable")
        source = await self._session.scalar(
            select(EvidenceSource)
            .where(
                EvidenceSource.tenant_id == tenant_id,
                EvidenceSource.source_id == version.source_id,
                EvidenceSource.case_id.is_not(None),
            )
            .with_for_update()
        )
        if source is None or source.case_id is None or source.lifecycle_status != "active":
            raise HumanAttestationConflict("Evidence source is not active in the Case")
        return source, version

    # 1. 输入：调用方传入的 self、actor、case_id、permission。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 HumanAttestationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _require_case_permission(
        self, *, actor: AuthorizedActor, case_id: UUID, permission: Permission
    ) -> None:
        await self._authorization.require(actor, permission, ResourceRef(ResourceType.CASE, case_id))

    # 1. 输入：调用方传入的 actor。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 HumanAttestationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_reviewer(actor: AuthorizedActor) -> None:
        require_human_actor(actor)
        if HumanRole.COMPLIANCE_REVIEWER not in actor.roles:
            raise AuthorizationDenied("A Compliance Reviewer is required")

    # 1. 输入：调用方传入的 request。
    # 2. 逻辑：验证输入和业务约束，并遵守 HumanAttestationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_request(request: HumanAttestationRequest) -> None:
        fields = (
            request.external_system_category,
            request.external_reference,
            request.signed_statement,
            request.signed_reason,
        )
        if any(not value.strip() for value in fields):
            raise HumanAttestationConflict("Attestation category, reference, statement, and reason are required")
