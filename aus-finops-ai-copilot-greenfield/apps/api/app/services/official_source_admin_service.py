"""Four-eyes, metadata-only administration for official policy source allowlists."""

from __future__ import annotations

import hashlib
import ipaddress
import json
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import unquote, urlsplit
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.official_source import (
    OfficialSourceAllowlist,
    OfficialSourceAllowlistVersion,
    OfficialSourceSyncJob,
)
from apps.api.app.models.security import (
    ApprovalPurpose,
    ApprovalRequest,
    ApprovalRequestStatus,
    Decision,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.official_sources import OfficialSourceMetadata, OfficialSourceProposal
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import (
    AuthorizationDenied,
    has_base_permission,
    require_human_actor,
)
from apps.api.app.security.types import AuthorizedActor, HumanRole
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.four_eyes_approval_service import FourEyesApprovalService
from packages.schemas.policy_types import OfficialSourceStatus


class OfficialSourceConflict(ValueError):
    """The requested allowlist state transition is unsafe or stale."""


class OfficialSourceValidationError(ValueError):
    """A proposed source address is not a safe allowlist configuration."""


class OfficialSourceAdminService:
    _APPROVAL_TTL = timedelta(hours=24)

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._approvals = FourEyesApprovalService(session, SecurityRepository(session))
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、request、source_id、expected_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceMetadata；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def propose(
        self,
        *,
        actor: AuthorizedActor,
        request: OfficialSourceProposal,
        source_id: UUID | None = None,
        expected_version: int | None = None,
    ) -> OfficialSourceMetadata:
        self._require(actor, Permission.OFFICIAL_SOURCE_PROPOSE)
        normalized = _normalize_proposal(request)
        async with self._session.begin():
            if source_id is None:
                return await self._create_source(actor=actor, request=request, normalized=normalized)
            return await self._change_source(
                actor=actor,
                source_id=source_id,
                expected_version=expected_version,
                request=request,
                normalized=normalized,
            )

    # 1. 输入：调用方传入的 self、actor、source_id、decision、expected_version、reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceMetadata；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decide(
        self,
        *,
        actor: AuthorizedActor,
        source_id: UUID,
        decision: Literal["approve", "reject"],
        expected_version: int,
        reason: str,
    ) -> OfficialSourceMetadata:
        self._require(actor, Permission.OFFICIAL_SOURCE_APPROVE)
        if not reason.strip():
            raise OfficialSourceConflict("official_source_decision_reason_required")
        async with self._session.begin():
            source = await self._locked_source(source_id)
            self._require_version(source, expected_version)
            pending = await self._pending_version(source)
            approval_request_id = pending.approval_request_id
            if approval_request_id is None:
                raise OfficialSourceConflict("official_source_approval_not_pending")
            approval = await self._approvals.decide(
                actor=actor,
                request_id=approval_request_id,
                decision=Decision(decision),
                reason=reason,
            )
            if approval.target_id != pending.allowlist_version_id or approval.target_hash != pending.configuration_hash:
                raise OfficialSourceConflict("official_source_approval_target_mismatch")
            if decision == "approve":
                source.current_allowlist_version_id = pending.allowlist_version_id
                source.pending_allowlist_version_id = None
                source.lifecycle_status = OfficialSourceStatus.ACTIVE.value
                self._session.add(
                    OfficialSourceSyncJob(
                        source_id=source.source_id,
                        source_config_version=str(pending.allowlist_version_id),
                        status="pending",
                        cancel_requested=False,
                        attempts=0,
                        available_at=datetime.now(UTC),
                        version=1,
                    )
                )
                action = "official_source.approved"
            else:
                source.pending_allowlist_version_id = None
                source.lifecycle_status = (
                    OfficialSourceStatus.REJECTED.value
                    if source.current_allowlist_version_id is None
                    else OfficialSourceStatus.SUSPENDED.value
                    if source.lifecycle_status == OfficialSourceStatus.SUSPENDED.value
                    else OfficialSourceStatus.ACTIVE.value
                )
                action = "official_source.rejected"
            source.version += 1
            await self._session.flush()
            if decision == "approve":
                job = await self._session.scalar(
                    select(OfficialSourceSyncJob)
                    .where(
                        OfficialSourceSyncJob.source_id == source.source_id,
                        OfficialSourceSyncJob.source_config_version
                        == str(pending.allowlist_version_id),
                    )
                    .with_for_update()
                )
                if job is None:
                    raise OfficialSourceConflict("official_source_sync_job_unavailable")
                self._session.add(
                    OutboxEvent(
                        scope_kind="platform",
                        tenant_id=None,
                        event_type="official.source.sync.requested",
                        reference_type="official_source_sync_job",
                        reference_id=job.sync_job_id,
                        routing_key="official_policy_sync",
                        idempotency_key=f"official.source.sync.requested:{job.sync_job_id}",
                    )
                )
            await self._audit_source(actor=actor, source=source, action=action, reason=reason)
            return await self._metadata(source)

    # 1. 输入：调用方传入的 self、actor、source_id、expected_version、reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceMetadata；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def suspend(
        self,
        *,
        actor: AuthorizedActor,
        source_id: UUID,
        expected_version: int,
        reason: str,
    ) -> OfficialSourceMetadata:
        self._require(actor, Permission.OFFICIAL_SOURCE_SUSPEND)
        if not reason.strip():
            raise OfficialSourceConflict("official_source_suspension_reason_required")
        async with self._session.begin():
            source = await self._locked_source(source_id)
            self._require_version(source, expected_version)
            if source.lifecycle_status == OfficialSourceStatus.SUSPENDED.value:
                raise OfficialSourceConflict("official_source_already_suspended")
            pending = await self._version_by_id(source.pending_allowlist_version_id)
            if pending is not None and pending.approval_request_id is not None:
                approval = await self._session.get(ApprovalRequest, pending.approval_request_id)
                if approval is not None and approval.status == ApprovalRequestStatus.PENDING:
                    approval.status = ApprovalRequestStatus.CANCELLED
                source.pending_allowlist_version_id = None
            source.lifecycle_status = OfficialSourceStatus.SUSPENDED.value
            source.version += 1
            await self._session.execute(
                update(OfficialSourceSyncJob)
                .where(
                    OfficialSourceSyncJob.source_id == source.source_id,
                    OfficialSourceSyncJob.status.in_(("pending", "retry_pending")),
                )
                .values(cancel_requested=True, version=OfficialSourceSyncJob.version + 1)
            )
            await self._session.flush()
            await self._audit_source(
                actor=actor, source=source, action="official_source.suspended", reason=reason
            )
            return await self._metadata(source)

    # 1. 输入：调用方传入的 self、actor、source_id、request_id、expected_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceMetadata；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def request_reenable(
        self,
        *,
        actor: AuthorizedActor,
        source_id: UUID,
        request_id: UUID,
        expected_version: int,
    ) -> OfficialSourceMetadata:
        self._require(actor, Permission.OFFICIAL_SOURCE_PROPOSE)
        async with self._session.begin():
            source = await self._locked_source(source_id)
            self._require_version(source, expected_version)
            if source.lifecycle_status != OfficialSourceStatus.SUSPENDED.value:
                raise OfficialSourceConflict("official_source_not_suspended")
            current = await self._current_version(source)
            duplicate = await self._version_for_request(source.source_id, request_id)
            if duplicate is not None:
                return await self._metadata(source)
            pending = await self._new_pending_version(
                actor=actor,
                source=source,
                proposal_request_id=request_id,
                https_origin=current.https_origin,
                path_prefixes=tuple(current.allowed_path_prefixes),
                entrypoint_url=_required_entrypoint(current.entrypoint_url),
                expected_content_types=tuple(current.expected_content_types),
                sync_schedule_ref=current.sync_schedule_ref,
            )
            source.pending_allowlist_version_id = pending.allowlist_version_id
            source.version += 1
            await self._session.flush()
            await self._audit_source(
                actor=actor,
                source=source,
                action="official_source.reenable_requested",
                reason="four_eyes_required",
            )
            return await self._metadata(source)

    # 1. 输入：调用方传入的 self、actor、source_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceMetadata；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get(self, *, actor: AuthorizedActor, source_id: UUID) -> OfficialSourceMetadata:
        self._require(actor, Permission.OFFICIAL_SOURCE_READ_METADATA)
        source = await self._session.get(OfficialSourceAllowlist, source_id)
        if source is None:
            raise OfficialSourceConflict("official_source_not_found")
        return await self._metadata(source)

    # 1. 输入：调用方传入的 self、actor。
    # 2. 逻辑：按范围列出目标记录，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[OfficialSourceMetadata, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list(self, *, actor: AuthorizedActor) -> tuple[OfficialSourceMetadata, ...]:
        self._require(actor, Permission.OFFICIAL_SOURCE_READ_METADATA)
        sources = await self._session.scalars(
            select(OfficialSourceAllowlist).order_by(
                OfficialSourceAllowlist.authority, OfficialSourceAllowlist.source_id
            )
        )
        return tuple([await self._metadata(source) for source in sources])

    # 1. 输入：调用方传入的 self、actor、request、normalized。
    # 2. 逻辑：创建新的领域记录，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceMetadata；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _create_source(
        self,
        *,
        actor: AuthorizedActor,
        request: OfficialSourceProposal,
        normalized: _NormalizedProposal,
    ) -> OfficialSourceMetadata:
        source = await self._session.get(OfficialSourceAllowlist, request.client_request_id)
        if source is not None:
            duplicate = await self._version_for_request(source.source_id, request.client_request_id)
            if duplicate is None:
                raise OfficialSourceConflict("official_source_request_id_conflict")
            return await self._metadata(source)
        source = OfficialSourceAllowlist(
            source_id=request.client_request_id,
            authority=normalized.authority,
            jurisdiction=normalized.jurisdiction,
            lifecycle_status=OfficialSourceStatus.PENDING_APPROVAL.value,
            version=1,
        )
        self._session.add(source)
        await self._session.flush()
        pending = await self._new_pending_version(
            actor=actor,
            source=source,
            proposal_request_id=request.client_request_id,
            https_origin=normalized.https_origin,
            path_prefixes=normalized.path_prefixes,
            entrypoint_url=normalized.entrypoint_url,
            expected_content_types=normalized.expected_content_types,
            sync_schedule_ref=normalized.sync_schedule_ref,
        )
        source.pending_allowlist_version_id = pending.allowlist_version_id
        await self._session.flush()
        await self._audit_source(
            actor=actor, source=source, action="official_source.proposed", reason="four_eyes_required"
        )
        return await self._metadata(source)

    # 1. 输入：调用方传入的 self、actor、source_id、expected_version、request、normalized。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceMetadata；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _change_source(
        self,
        *,
        actor: AuthorizedActor,
        source_id: UUID,
        expected_version: int | None,
        request: OfficialSourceProposal,
        normalized: _NormalizedProposal,
    ) -> OfficialSourceMetadata:
        if expected_version is None:
            raise OfficialSourceConflict("official_source_expected_version_required")
        source = await self._locked_source(source_id)
        self._require_version(source, expected_version)
        if source.lifecycle_status == OfficialSourceStatus.SUSPENDED.value:
            raise OfficialSourceConflict("official_source_reenable_requires_separate_approval")
        if source.authority != normalized.authority or source.jurisdiction != normalized.jurisdiction:
            raise OfficialSourceConflict("official_source_identity_is_immutable")
        duplicate = await self._version_for_request(source.source_id, request.client_request_id)
        if duplicate is not None:
            return await self._metadata(source)
        if source.pending_allowlist_version_id is not None:
            raise OfficialSourceConflict("official_source_approval_already_pending")
        pending = await self._new_pending_version(
            actor=actor,
            source=source,
            proposal_request_id=request.client_request_id,
            https_origin=normalized.https_origin,
            path_prefixes=normalized.path_prefixes,
            entrypoint_url=normalized.entrypoint_url,
            expected_content_types=normalized.expected_content_types,
            sync_schedule_ref=normalized.sync_schedule_ref,
        )
        source.pending_allowlist_version_id = pending.allowlist_version_id
        source.version += 1
        await self._session.flush()
        await self._audit_source(
            actor=actor, source=source, action="official_source.change_proposed", reason="four_eyes_required"
        )
        return await self._metadata(source)

    # 1. 输入：调用方传入的 self、actor、source、proposal_request_id、https_origin、path_prefixes、entrypoint_url、expected_content_types、sync_schedule_ref。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceAllowlistVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _new_pending_version(
        self,
        *,
        actor: AuthorizedActor,
        source: OfficialSourceAllowlist,
        proposal_request_id: UUID,
        https_origin: str,
        path_prefixes: tuple[str, ...],
        entrypoint_url: str,
        expected_content_types: tuple[str, ...],
        sync_schedule_ref: str,
    ) -> OfficialSourceAllowlistVersion:
        previous = source.current_allowlist_version_id
        configuration_hash = _configuration_hash(
            authority=source.authority,
            jurisdiction=source.jurisdiction,
            https_origin=https_origin,
            path_prefixes=path_prefixes,
            entrypoint_url=entrypoint_url,
            expected_content_types=expected_content_types,
            sync_schedule_ref=sync_schedule_ref,
        )
        version_number = await self._next_version_number(source.source_id)
        pending = OfficialSourceAllowlistVersion(
            allowlist_version_id=uuid4(),
            source_id=source.source_id,
            https_origin=https_origin,
            allowed_path_prefixes=list(path_prefixes),
            entrypoint_url=entrypoint_url,
            redirect_policy="same_origin",
            expected_content_types=list(expected_content_types),
            sync_schedule_ref=sync_schedule_ref,
            proposal_request_id=proposal_request_id,
            previous_allowlist_version_id=previous,
            configuration_hash=configuration_hash,
            version_number=version_number,
        )
        approval = await self._approvals.propose(
            actor=actor,
            purpose=ApprovalPurpose.OFFICIAL_SOURCE_ALLOWLIST,
            target_type="official_source_allowlist_version",
            target_id=pending.allowlist_version_id,
            target_version=source.version,
            target_hash=configuration_hash,
            expires_at=datetime.now(UTC) + self._APPROVAL_TTL,
        )
        pending.approval_request_id = approval.request_id
        self._session.add(pending)
        await self._session.flush()
        return pending

    # 1. 输入：调用方传入的 self、source。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceMetadata；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _metadata(self, source: OfficialSourceAllowlist) -> OfficialSourceMetadata:
        current = await self._version_by_id(source.current_allowlist_version_id)
        pending = await self._version_by_id(source.pending_allowlist_version_id)
        visible = current or pending
        return OfficialSourceMetadata(
            source_id=source.source_id,
            authority=source.authority,
            jurisdiction=source.jurisdiction,
            https_origin=visible.https_origin if visible else None,
            path_prefixes=tuple(visible.allowed_path_prefixes) if visible else (),
            entrypoint_url=visible.entrypoint_url if visible else None,
            status=OfficialSourceStatus(source.lifecycle_status),
            current_config_version_id=source.current_allowlist_version_id,
            pending_config_version_id=source.pending_allowlist_version_id,
            current_configuration_hash=current.configuration_hash if current else None,
            pending_configuration_hash=pending.configuration_hash if pending else None,
            version=source.version,
        )

    # 1. 输入：调用方传入的 self、source_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceAllowlist；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _locked_source(self, source_id: UUID) -> OfficialSourceAllowlist:
        source = await self._session.scalar(
            select(OfficialSourceAllowlist)
            .where(OfficialSourceAllowlist.source_id == source_id)
            .with_for_update()
        )
        if source is None:
            raise OfficialSourceConflict("official_source_not_found")
        return source

    # 1. 输入：调用方传入的 self、source。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceAllowlistVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _pending_version(
        self, source: OfficialSourceAllowlist
    ) -> OfficialSourceAllowlistVersion:
        pending = await self._version_by_id(source.pending_allowlist_version_id)
        if pending is None or pending.approval_request_id is None:
            raise OfficialSourceConflict("official_source_approval_not_pending")
        return pending

    # 1. 输入：调用方传入的 self、source。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceAllowlistVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _current_version(
        self, source: OfficialSourceAllowlist
    ) -> OfficialSourceAllowlistVersion:
        current = await self._version_by_id(source.current_allowlist_version_id)
        if current is None:
            raise OfficialSourceConflict("official_source_current_configuration_missing")
        return current

    # 1. 输入：调用方传入的 self、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceAllowlistVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _version_by_id(
        self, version_id: UUID | None
    ) -> OfficialSourceAllowlistVersion | None:
        if version_id is None:
            return None
        version = await self._session.get(OfficialSourceAllowlistVersion, version_id)
        return version if isinstance(version, OfficialSourceAllowlistVersion) else None

    # 1. 输入：调用方传入的 self、source_id、request_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSourceAllowlistVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _version_for_request(
        self, source_id: UUID, request_id: UUID
    ) -> OfficialSourceAllowlistVersion | None:
        version = await self._session.scalar(
            select(OfficialSourceAllowlistVersion).where(
                OfficialSourceAllowlistVersion.source_id == source_id,
                OfficialSourceAllowlistVersion.proposal_request_id == request_id,
            )
        )
        return version if isinstance(version, OfficialSourceAllowlistVersion) else None

    # 1. 输入：调用方传入的 self、source_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _next_version_number(self, source_id: UUID) -> int:
        latest = await self._session.scalar(
            select(OfficialSourceAllowlistVersion.version_number)
            .where(OfficialSourceAllowlistVersion.source_id == source_id)
            .order_by(OfficialSourceAllowlistVersion.version_number.desc())
            .limit(1)
        )
        return (latest or 0) + 1

    # 1. 输入：调用方传入的 source、expected_version。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_version(source: OfficialSourceAllowlist, expected_version: int) -> None:
        if source.version != expected_version:
            raise OfficialSourceConflict("stale_official_source")

    # 1. 输入：调用方传入的 actor、permission。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require(actor: AuthorizedActor, permission: Permission) -> None:
        require_human_actor(actor)
        if HumanRole.SYSTEM_ADMINISTRATOR not in actor.roles or not has_base_permission(actor, permission):
            raise AuthorizationDenied("official_source_administrator_required")

    # 1. 输入：调用方传入的 self、actor、source、action、reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialSourceAdminService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _audit_source(
        self, *, actor: AuthorizedActor, source: OfficialSourceAllowlist, action: str, reason: str
    ) -> None:
        await self._audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                actor=actor,
                action=action,
                object_type="official_source_allowlist",
                object_id=str(source.source_id),
                data_classification="operational",
                before_summary=None,
                after_summary={"status": source.lifecycle_status, "version": source.version},
                metadata={"reason_code": reason, "authority": source.authority},
            )
        )


class _NormalizedProposal:
    # 1. 输入：调用方传入的 self、authority、jurisdiction、https_origin、path_prefixes、entrypoint_url、expected_content_types、sync_schedule_ref。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 _NormalizedProposal 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        *,
        authority: str,
        jurisdiction: str,
        https_origin: str,
        path_prefixes: tuple[str, ...],
        entrypoint_url: str,
        expected_content_types: tuple[str, ...],
        sync_schedule_ref: str,
    ) -> None:
        self.authority = authority
        self.jurisdiction = jurisdiction
        self.https_origin = https_origin
        self.path_prefixes = path_prefixes
        self.entrypoint_url = entrypoint_url
        self.expected_content_types = expected_content_types
        self.sync_schedule_ref = sync_schedule_ref


# 1. 输入：调用方传入的 request。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 _NormalizedProposal；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _normalize_proposal(request: OfficialSourceProposal) -> _NormalizedProposal:
    origin = _normalize_origin(request.https_origin)
    path_prefixes = _unique_sorted(_normalize_path_prefix(value) for value in request.path_prefixes)
    return _NormalizedProposal(
        authority=request.authority.strip(),
        jurisdiction=request.jurisdiction.strip().upper(),
        https_origin=origin,
        path_prefixes=path_prefixes,
        entrypoint_url=_normalize_entrypoint(
            request.entrypoint_url,
            origin=origin,
            path_prefixes=path_prefixes,
        ),
        expected_content_types=_unique_sorted(
            _normalize_content_type(value) for value in request.expected_content_types
        ),
        sync_schedule_ref=_normalize_schedule_ref(request.sync_schedule_ref),
    )


# 1. 输入：调用方传入的 value。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _normalize_origin(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise OfficialSourceValidationError("official_source_origin_must_be_https_origin")
    try:
        host = parsed.hostname.encode("idna").decode("ascii").lower()
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise OfficialSourceValidationError("official_source_ip_literal_forbidden")
    if (
        host == "localhost"
        or "." not in host
        or "*" in host
        or any(part.startswith("xn--") for part in host.split("."))
    ):
        raise OfficialSourceValidationError("official_source_hostname_forbidden")
    try:
        port = parsed.port
    except ValueError as error:
        raise OfficialSourceValidationError("official_source_port_invalid") from error
    if port not in {None, 443}:
        raise OfficialSourceValidationError("official_source_port_forbidden")
    return f"https://{host}"


# 1. 输入：调用方传入的 value。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _normalize_path_prefix(value: str) -> str:
    if not value.startswith("/") or "?" in value or "#" in value or "\\" in value:
        raise OfficialSourceValidationError("official_source_path_prefix_invalid")
    decoded = unquote(unquote(value))
    if "//" in decoded or "\\" in decoded or any(part in {".", ".."} for part in decoded.split("/")):
        raise OfficialSourceValidationError("official_source_path_traversal_forbidden")
    if any(ord(character) < 32 for character in decoded):
        raise OfficialSourceValidationError("official_source_path_prefix_invalid")
    return "/" if decoded == "/" else decoded.rstrip("/")


# 1. 输入：调用方传入的 value、origin、path_prefixes。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _normalize_entrypoint(value: str, *, origin: str, path_prefixes: tuple[str, ...]) -> str:
    try:
        parsed = urlsplit(value)
    except ValueError as error:
        raise OfficialSourceValidationError("official_source_entrypoint_invalid") from error
    if parsed.fragment or parsed.username is not None or parsed.password is not None:
        raise OfficialSourceValidationError("official_source_entrypoint_invalid")
    target_origin = _normalize_origin(f"{parsed.scheme}://{parsed.netloc}")
    path = _normalize_path_prefix(parsed.path or "/")
    if target_origin != origin or not any(
        prefix == "/" or path == prefix or path.startswith(f"{prefix}/")
        for prefix in path_prefixes
    ):
        raise OfficialSourceValidationError("official_source_entrypoint_outside_allowlist")
    return f"{target_origin}{path}" + (f"?{parsed.query}" if parsed.query else "")


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _required_entrypoint(value: str | None) -> str:
    if value is None:
        raise OfficialSourceConflict("official_source_entrypoint_required")
    return value


# 1. 输入：调用方传入的 value。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _normalize_content_type(value: str) -> str:
    content_type = value.strip().lower()
    if "/" not in content_type or "*" in content_type or ";" in content_type or any(
        character.isspace() for character in content_type
    ):
        raise OfficialSourceValidationError("official_source_content_type_invalid")
    return content_type


# 1. 输入：调用方传入的 value。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _normalize_schedule_ref(value: str) -> str:
    result = value.strip()
    if not result or any(character.isspace() for character in result) or any(
        character in result for character in ("/", "\\", "?")
    ):
        raise OfficialSourceValidationError("official_source_schedule_ref_invalid")
    return result


# 1. 输入：调用方传入的 values。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _unique_sorted(values: Iterable[str]) -> tuple[str, ...]:
    result = tuple(sorted(set(values)))
    if not result:
        raise OfficialSourceValidationError("official_source_values_required")
    return result


# 1. 输入：调用方传入的 authority、jurisdiction、https_origin、path_prefixes、entrypoint_url、expected_content_types、sync_schedule_ref。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _configuration_hash(
    *,
    authority: str,
    jurisdiction: str,
    https_origin: str,
    path_prefixes: tuple[str, ...],
    entrypoint_url: str,
    expected_content_types: tuple[str, ...],
    sync_schedule_ref: str,
) -> str:
    payload = {
        "authority": authority,
        "jurisdiction": jurisdiction,
        "https_origin": https_origin,
        "path_prefixes": path_prefixes,
        "entrypoint_url": entrypoint_url,
        "expected_content_types": expected_content_types,
        "sync_schedule_ref": sync_schedule_ref,
        "redirect_policy": "same_origin",
    }
    encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()
