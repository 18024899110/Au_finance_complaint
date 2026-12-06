"""Keep Draft viewing separate from explicit copy and export authorization."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.draft import DraftVersion
from apps.api.app.repositories.export_repository import ExportRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.export_eligibility_service import ExportEligibilityService
from packages.schemas.drafts import ApprovedCopyPayload, DraftContentCapabilities


class DraftContentCapabilityService:
    """Evaluate and execute application-level Draft content capabilities."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftContentCapabilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = ExportRepository(session)
        self._authorization = AuthorizationService(SecurityRepository(session))
        self._eligibility = ExportEligibilityService(session)
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftContentCapabilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftContentCapabilities；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def capabilities(
        self, *, actor: AuthorizedActor, draft_version_id: UUID
    ) -> DraftContentCapabilities:
        draft = await self._readable_draft(actor=actor, draft_version_id=draft_version_id)
        decision = await self._repository.current_approval(
            tenant_id=actor.tenant_id,
            draft_version_id=draft.draft_version_id,
            content_hash=draft.content_hash,
        )
        if decision is None:
            return DraftContentCapabilities(
                can_copy=False,
                can_download=False,
                can_export=False,
                denial_reason_codes=("approval_not_current",),
            )
        copy_allowed = await self._can_use_permission(
            actor=actor,
            permission=Permission.DRAFT_COPY,
            draft_version_id=draft.draft_version_id,
            content_hash=draft.content_hash,
            approval_decision_id=decision.decision_id,
            require_export_enabled=False,
        )
        export_allowed = await self._can_use_permission(
            actor=actor,
            permission=Permission.DRAFT_EXPORT,
            draft_version_id=draft.draft_version_id,
            content_hash=draft.content_hash,
            approval_decision_id=decision.decision_id,
            require_export_enabled=True,
        )
        artifact = await self._repository.artifact_for_draft(
            tenant_id=actor.tenant_id, draft_version_id=draft.draft_version_id
        )
        download_allowed = artifact is not None and await self._can_use_permission(
            actor=actor,
            permission=Permission.EXPORT_READ,
            draft_version_id=draft.draft_version_id,
            content_hash=draft.content_hash,
            approval_decision_id=decision.decision_id,
            require_export_enabled=False,
        )
        denials = tuple(
            reason
            for allowed, reason in (
                (copy_allowed, "copy_not_authorized"),
                (download_allowed, "download_not_authorized"),
                (export_allowed, "export_not_authorized"),
            )
            if not allowed
        )
        return DraftContentCapabilities(
            can_copy=copy_allowed,
            can_download=download_allowed,
            can_export=export_allowed,
            denial_reason_codes=denials,
        )

    # 1. 输入：调用方传入的 self、actor、draft_version_id、expected_content_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftContentCapabilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 ApprovedCopyPayload；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def copy_payload(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
        expected_content_hash: str,
    ) -> ApprovedCopyPayload:
        async with self._transaction():
            draft = await self._readable_draft(actor=actor, draft_version_id=draft_version_id)
            await self._authorization.require(
                actor,
                Permission.DRAFT_COPY,
                ResourceRef(ResourceType.CASE, draft.case_id),
            )
            decision = await self._repository.current_approval(
                tenant_id=actor.tenant_id,
                draft_version_id=draft.draft_version_id,
                content_hash=draft.content_hash,
            )
            if decision is None:
                raise AuthorizationDenied("Draft approval is not currently effective")
            await self._eligibility.assert_approved_target(
                tenant_id=actor.tenant_id,
                draft_version_id=draft.draft_version_id,
                expected_content_hash=expected_content_hash,
                expected_approval_decision_id=decision.decision_id,
                require_export_enabled=False,
            )
            receipt = await self._audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor,
                    action="draft.copy.granted",
                    object_type="draft_version",
                    object_id=str(draft.draft_version_id),
                    data_classification="case_metadata",
                    before_summary=None,
                    after_summary={"content_hash": draft.content_hash},
                    metadata={"approval_decision_id": str(decision.decision_id)},
                )
            )
            return ApprovedCopyPayload(
                draft_version_id=draft.draft_version_id,
                content_hash=draft.content_hash,
                canonical_content=draft.canonical_content,
                audit_receipt_id=receipt.audit_id,
            )

    # 1. 输入：调用方传入的 self、actor、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftContentCapabilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _readable_draft(
        self, *, actor: AuthorizedActor, draft_version_id: UUID
    ) -> DraftVersion:
        draft = await self._repository.draft_for_scope(
            tenant_id=actor.tenant_id, draft_version_id=draft_version_id
        )
        if draft is None:
            raise AuthorizationDenied("Draft is unavailable")
        await self._authorization.require(
            actor, Permission.DRAFT_READ, ResourceRef(ResourceType.CASE, draft.case_id)
        )
        return draft

    # 1. 输入：调用方传入的 self、actor、permission、draft_version_id、content_hash、approval_decision_id、require_export_enabled。
    # 2. 逻辑：判断当前状态是否允许该操作，并遵守 DraftContentCapabilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _can_use_permission(
        self,
        *,
        actor: AuthorizedActor,
        permission: Permission,
        draft_version_id: UUID,
        content_hash: str,
        approval_decision_id: UUID,
        require_export_enabled: bool,
    ) -> bool:
        draft = await self._repository.draft_for_scope(
            tenant_id=actor.tenant_id, draft_version_id=draft_version_id
        )
        if draft is None:
            return False
        try:
            await self._authorization.require(
                actor, permission, ResourceRef(ResourceType.CASE, draft.case_id)
            )
            await self._eligibility.assert_approved_target(
                tenant_id=actor.tenant_id,
                draft_version_id=draft_version_id,
                expected_content_hash=content_hash,
                expected_approval_decision_id=approval_decision_id,
                require_export_enabled=require_export_enabled,
            )
        except AuthorizationDenied:
            return False
        return True

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftContentCapabilityService 所属的业务约束。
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
