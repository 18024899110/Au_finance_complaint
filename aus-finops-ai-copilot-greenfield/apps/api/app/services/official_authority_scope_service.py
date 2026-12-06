"""Versioned, four-eyes governance for official-policy authority scopes."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotLifecycleState,
    OfficialSourceAllowlist,
)
from apps.api.app.models.security import (
    ActiveConfiguration,
    ApprovalPurpose,
    ApprovalRequestStatus,
    ConfigurationVersion,
    Decision,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import (
    AuthorizationDenied,
    has_base_permission,
    require_human_actor,
)
from apps.api.app.security.types import AuthorizedActor, HumanRole
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.four_eyes_approval_service import FourEyesApprovalService
from packages.schemas.retrieval_types import OfficialAuthorityScope

_KEY_PREFIX = "official_authority_scope"
_SCHEMA_VERSION = "official-authority-scope-v1"
_APPROVAL_TTL = timedelta(hours=24)


class OfficialAuthorityScopeConflict(ValueError):
    """A scope cannot safely transition or resolve."""


class OfficialAuthorityScopeProposal(BaseModel):
    """A complete exact source set for one product area and jurisdiction."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    product_area: str = Field(min_length=1)
    jurisdiction: str = Field(min_length=1)
    source_ids: tuple[UUID, ...] = Field(min_length=1)


class OfficialAuthorityScopeService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialAuthorityScopeService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._approvals = FourEyesApprovalService(session, SecurityRepository(session))
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、proposal。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialAuthorityScopeService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[OfficialAuthorityScope, UUID]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def propose(
        self, *, actor: AuthorizedActor, proposal: OfficialAuthorityScopeProposal
    ) -> tuple[OfficialAuthorityScope, UUID]:
        self._require_proposer(actor)
        proposal = _normalize_proposal(proposal)
        key = _scope_key(proposal.product_area, proposal.jurisdiction)
        async with self._session.begin():
            await self._validate_sources(source_ids=proposal.source_ids, jurisdiction=proposal.jurisdiction)
            payload = _payload(proposal)
            record = ConfigurationVersion(
                tenant_id=None,
                key=key,
                version=await self._next_version(key),
                schema_version=_SCHEMA_VERSION,
                payload=payload,
                payload_hash=_payload_hash(payload),
                status="pending_approval",
                created_by=actor.user_id,
            )
            self._session.add(record)
            await self._session.flush()
            approval = await self._approvals.propose(
                actor=actor,
                purpose=ApprovalPurpose.OFFICIAL_AUTHORITY_SCOPE,
                target_type="official_authority_scope",
                target_id=record.configuration_version_id,
                target_version=record.version,
                target_hash=record.payload_hash,
                expires_at=datetime.now(UTC) + _APPROVAL_TTL,
            )
            await self._audit.record(
                AuditEvent(
                    tenant_id=None,
                    actor=actor,
                    action="official_authority_scope.proposed",
                    object_type="configuration_version",
                    object_id=str(record.configuration_version_id),
                    data_classification="operational",
                    before_summary=None,
                    after_summary={"key": key, "version": record.version, "status": record.status},
                    metadata={"payload_hash": record.payload_hash},
                )
            )
            return _scope(record), approval.request_id

    # 1. 输入：调用方传入的 self、actor、approval_request_id、decision、reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialAuthorityScopeService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialAuthorityScope | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decide(
        self, *, actor: AuthorizedActor, approval_request_id: UUID, decision: Decision, reason: str
    ) -> OfficialAuthorityScope | None:
        self._require_reviewer(actor)
        async with self._session.begin():
            approval = await self._approvals.decide(
                actor=actor,
                request_id=approval_request_id,
                decision=decision,
                reason=reason,
            )
            if approval.purpose != ApprovalPurpose.OFFICIAL_AUTHORITY_SCOPE.value:
                raise OfficialAuthorityScopeConflict("approval_request_has_wrong_purpose")
            record = await self._session.scalar(
                select(ConfigurationVersion)
                .where(ConfigurationVersion.configuration_version_id == approval.target_id)
                .with_for_update()
            )
            if record is None or not record.key.startswith(f"{_KEY_PREFIX}:"):
                raise OfficialAuthorityScopeConflict("scope_configuration_not_found")
            if approval.target_hash != record.payload_hash or approval.target_version != record.version:
                raise OfficialAuthorityScopeConflict("scope_configuration_changed")
            if decision is Decision.REJECT:
                record.status = "rejected"
                return None
            if approval.status != ApprovalRequestStatus.APPROVED:
                raise OfficialAuthorityScopeConflict("scope_approval_not_approved")
            proposal = _proposal_from_payload(record.payload)
            await self._validate_sources(source_ids=proposal.source_ids, jurisdiction=proposal.jurisdiction)
            active = await self._session.scalar(
                select(ActiveConfiguration)
                .where(ActiveConfiguration.tenant_id.is_(None), ActiveConfiguration.key == record.key)
                .with_for_update()
            )
            if active is None:
                self._session.add(
                    ActiveConfiguration(
                        tenant_id=None, key=record.key, configuration_version_id=record.configuration_version_id
                    )
                )
            else:
                active.configuration_version_id = record.configuration_version_id
                active.version += 1
            record.status = "active"
            await self._audit.record(
                AuditEvent(
                    tenant_id=None,
                    actor=actor,
                    action="official_authority_scope.activated",
                    object_type="configuration_version",
                    object_id=str(record.configuration_version_id),
                    data_classification="operational",
                    before_summary=None,
                    after_summary={"key": record.key, "version": record.version, "status": record.status},
                    metadata={"approval_request_id": str(approval_request_id)},
                )
            )
            return _scope(record)

    # 1. 输入：调用方传入的 self、product_area、jurisdiction。
    # 2. 逻辑：解析并确定领域结论，并遵守 OfficialAuthorityScopeService 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialAuthorityScope；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def resolve(self, *, product_area: str, jurisdiction: str) -> OfficialAuthorityScope:
        key = _scope_key(product_area.strip(), jurisdiction.strip().upper())
        record = await self._session.scalar(
            select(ConfigurationVersion)
            .join(
                ActiveConfiguration,
                ActiveConfiguration.configuration_version_id == ConfigurationVersion.configuration_version_id,
            )
            .where(ActiveConfiguration.tenant_id.is_(None), ActiveConfiguration.key == key)
        )
        if record is None or record.status != "active":
            raise OfficialAuthorityScopeConflict("official_authority_scope_unavailable")
        proposal = _proposal_from_payload(record.payload)
        await self._validate_sources(source_ids=proposal.source_ids, jurisdiction=proposal.jurisdiction)
        return _scope(record)

    # 1. 输入：调用方传入的 self、key。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 OfficialAuthorityScopeService 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _next_version(self, key: str) -> int:
        current = await self._session.scalar(
            select(func.max(ConfigurationVersion.version)).where(
                ConfigurationVersion.tenant_id.is_(None), ConfigurationVersion.key == key
            )
        )
        return (current or 0) + 1

    # 1. 输入：调用方传入的 self、source_ids、jurisdiction。
    # 2. 逻辑：验证输入和业务约束，并遵守 OfficialAuthorityScopeService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _validate_sources(self, *, source_ids: tuple[UUID, ...], jurisdiction: str) -> None:
        sources = tuple(
            (
                await self._session.scalars(
                    select(OfficialSourceAllowlist).where(OfficialSourceAllowlist.source_id.in_(source_ids))
                )
            ).all()
        )
        if len(sources) != len(source_ids):
            raise OfficialAuthorityScopeConflict("official_authority_source_not_found")
        for source in sources:
            if source.lifecycle_status != "active" or source.jurisdiction != jurisdiction:
                raise OfficialAuthorityScopeConflict("official_authority_source_not_active")
            if source.current_snapshot_id is None:
                raise OfficialAuthorityScopeConflict("official_authority_snapshot_not_active")
            snapshot = await self._session.get(OfficialSnapshot, source.current_snapshot_id)
            state = await self._session.get(OfficialSnapshotLifecycleState, source.current_snapshot_id)
            if (
                snapshot is None
                or state is None
                or state.approval_status != "approved"
                or state.activation_status != "active"
            ):
                raise OfficialAuthorityScopeConflict("official_authority_snapshot_not_active")

    # 1. 输入：调用方传入的 actor。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 OfficialAuthorityScopeService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_proposer(actor: AuthorizedActor) -> None:
        require_human_actor(actor)
        if HumanRole.KNOWLEDGE_MANAGER not in actor.roles or not has_base_permission(
            actor, Permission.OFFICIAL_AUTHORITY_SCOPE_PROPOSE
        ):
            raise AuthorizationDenied("knowledge_manager_required")

    # 1. 输入：调用方传入的 actor。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 OfficialAuthorityScopeService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_reviewer(actor: AuthorizedActor) -> None:
        require_human_actor(actor)
        if HumanRole.COMPLIANCE_REVIEWER not in actor.roles or not has_base_permission(
            actor, Permission.OFFICIAL_AUTHORITY_SCOPE_APPROVE
        ):
            raise AuthorizationDenied("compliance_reviewer_required")


# 1. 输入：调用方传入的 proposal。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialAuthorityScopeProposal；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _normalize_proposal(proposal: OfficialAuthorityScopeProposal) -> OfficialAuthorityScopeProposal:
    return OfficialAuthorityScopeProposal(
        product_area=proposal.product_area.strip(),
        jurisdiction=proposal.jurisdiction.strip().upper(),
        source_ids=tuple(sorted(set(proposal.source_ids), key=str)),
    )


# 1. 输入：调用方传入的 product_area、jurisdiction。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _scope_key(product_area: str, jurisdiction: str) -> str:
    if not product_area or not jurisdiction:
        raise OfficialAuthorityScopeConflict("official_authority_scope_identity_required")
    return f"{_KEY_PREFIX}:{product_area}:{jurisdiction}"


# 1. 输入：调用方传入的 proposal。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _payload(proposal: OfficialAuthorityScopeProposal) -> dict[str, object]:
    return {
        "product_area": proposal.product_area,
        "jurisdiction": proposal.jurisdiction,
        "source_ids": [str(source_id) for source_id in proposal.source_ids],
    }


# 1. 输入：调用方传入的 payload。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _payload_hash(payload: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# 1. 输入：调用方传入的 payload。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialAuthorityScopeProposal；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _proposal_from_payload(payload: dict[str, object]) -> OfficialAuthorityScopeProposal:
    try:
        return OfficialAuthorityScopeProposal.model_validate(payload)
    except ValueError as error:
        raise OfficialAuthorityScopeConflict("official_authority_scope_payload_invalid") from error


# 1. 输入：调用方传入的 record。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialAuthorityScope；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _scope(record: ConfigurationVersion) -> OfficialAuthorityScope:
    proposal = _proposal_from_payload(record.payload)
    return OfficialAuthorityScope(
        configuration_version_id=record.configuration_version_id,
        configuration_version=record.version,
        product_area=proposal.product_area,
        jurisdiction=proposal.jurisdiction,
        source_ids=proposal.source_ids,
    )
