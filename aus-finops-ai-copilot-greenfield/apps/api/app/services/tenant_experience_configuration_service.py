"""Governed tenant enablement for the optional historical-experience feature.

This service is deliberately metadata-only.  It never reads a Case or an experience body and
never turns the feature on as a side effect of proposing a configuration.  A proposal is
disabled and kill-switched until an independent human System Administrator approves the exact
configuration and its versioned evaluation report.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.experience_operations import (
    ExperienceRescanJob,
    TenantExperienceFeatureConfig,
)
from apps.api.app.models.security import (
    ApprovalPurpose,
    Decision,
    KillSwitchScope,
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
from apps.api.app.services.experience_feature_gate import EXPERIENCE_FEATURE_KEY
from apps.api.app.services.four_eyes_approval_service import FourEyesApprovalService
from apps.api.app.services.kill_switch_service import KillSwitchService
from packages.schemas.experience import TenantExperienceFeatureConfigRef


class TenantExperienceConfigurationConflict(RuntimeError):
    """A proposal or recovery command cannot safely change durable feature state."""


class TenantExperienceConfigurationService:
    _APPROVAL_TTL = timedelta(hours=24)
    _REQUIRED_CONFIG_FIELDS = (
        "privacy_detector_policy_id",
        "generalization_policy_id",
        "reidentification_policy_id",
        "generation_config_id",
        "cooling_off_policy_id",
        "rescan_policy_id",
        "retention_policy_id",
        "retrieval_policy_id",
        "quota_policy_id",
    )

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantExperienceConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        repository = SecurityRepository(session)
        self._approvals = FourEyesApprovalService(session, repository)
        self._kill_switch = KillSwitchService(session, repository)
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、tenant_id、candidate_config、evaluation_report_id、operation_id、evaluation_report_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantExperienceConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def propose(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        candidate_config: TenantExperienceFeatureConfigRef,
        evaluation_report_id: UUID,
        operation_id: UUID,
        evaluation_report_hash: str | None = None,
    ) -> UUID:
        self._require_admin(actor, tenant_id)
        if candidate_config.tenant_id != tenant_id:
            raise TenantExperienceConfigurationConflict("configuration_tenant_mismatch")
        if not evaluation_report_hash or len(evaluation_report_hash) != 64:
            raise TenantExperienceConfigurationConflict("approved_evaluation_report_hash_required")
        if not candidate_config.config_version_id:
            raise TenantExperienceConfigurationConflict("configuration_version_required")
        if not operation_id:
            raise TenantExperienceConfigurationConflict("operation_id_required")
        configuration_hash = _configuration_hash(
            candidate_config=candidate_config,
            evaluation_report_id=evaluation_report_id,
            evaluation_report_hash=evaluation_report_hash,
        )
        async with self._transaction():
            existing = await self._session.scalar(
                select(TenantExperienceFeatureConfig)
                .where(
                    TenantExperienceFeatureConfig.tenant_id == tenant_id,
                    TenantExperienceFeatureConfig.config_version_id == candidate_config.config_version_id,
                )
                .with_for_update()
            )
            if existing is not None:
                if existing.configuration_hash != configuration_hash:
                    raise TenantExperienceConfigurationConflict("configuration_version_reused")
                return existing.feature_config_id
            config = TenantExperienceFeatureConfig(
                tenant_id=tenant_id,
                config_version_id=candidate_config.config_version_id,
                evaluation_report_id=evaluation_report_id,
                evaluation_report_hash=evaluation_report_hash,
                configuration_hash=configuration_hash,
                operation_id=operation_id,
                enabled=False,
                kill_switch_active=True,
                status="proposed",
                **{
                    field: getattr(candidate_config, field)
                    for field in self._REQUIRED_CONFIG_FIELDS
                },
            )
            self._session.add(config)
            await self._session.flush()
            request = await self._approvals.propose(
                actor=actor,
                purpose=ApprovalPurpose.EXPERIENCE_FEATURE_ENABLE,
                target_type="tenant_experience_feature_config",
                target_id=config.feature_config_id,
                target_version=config.version,
                target_hash=configuration_hash,
                expires_at=datetime.now(UTC) + self._APPROVAL_TTL,
            )
            config.approval_request_id = request.request_id
            config.four_eyes_approval_id = request.request_id
            await self._session.flush()
            await self._audit.record(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor=actor,
                    action="experience.feature.proposed",
                    object_type="tenant_experience_feature_config",
                    object_id=str(config.feature_config_id),
                    data_classification="operational",
                    before_summary=None,
                    after_summary={"status": config.status, "enabled": False},
                    metadata={"operation_id": str(operation_id), "evaluation_report_id": str(evaluation_report_id)},
                )
            )
            return config.feature_config_id

    # 1. 输入：调用方传入的 self、actor、proposal_id、expected_proposal_version、operation_id、evaluation_report_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantExperienceConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantExperienceFeatureConfigRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def approve_and_activate(
        self,
        *,
        actor: AuthorizedActor,
        proposal_id: UUID,
        expected_proposal_version: int,
        operation_id: UUID,
        evaluation_report_hash: str | None = None,
    ) -> TenantExperienceFeatureConfigRef:
        self._require_admin(actor, actor.tenant_id)
        if expected_proposal_version < 1:
            raise TenantExperienceConfigurationConflict("configuration_version_invalid")
        async with self._transaction():
            config = await self._session.scalar(
                select(TenantExperienceFeatureConfig)
                .where(
                    TenantExperienceFeatureConfig.feature_config_id == proposal_id,
                    TenantExperienceFeatureConfig.tenant_id == actor.tenant_id,
                )
                .with_for_update()
            )
            if config is None:
                raise TenantExperienceConfigurationConflict("experience_feature_proposal_not_found")
            if config.version != expected_proposal_version:
                raise TenantExperienceConfigurationConflict("stale_experience_feature_proposal")
            if config.status != "proposed" or config.approval_request_id is None:
                raise TenantExperienceConfigurationConflict("experience_feature_proposal_not_pending")
            if evaluation_report_hash is not None and len(evaluation_report_hash) != 64:
                raise TenantExperienceConfigurationConflict("evaluation_report_hash_invalid")
            if evaluation_report_hash != config.evaluation_report_hash:
                raise TenantExperienceConfigurationConflict("evaluation_report_hash_mismatch")
            decision = await self._approvals.decide(
                actor=actor,
                request_id=config.approval_request_id,
                decision=Decision.APPROVE,
                reason="tenant historical experience enablement approved",
            )
            if decision.target_hash != config.configuration_hash:
                raise TenantExperienceConfigurationConflict("configuration_approval_target_mismatch")
            await self._assert_activation_ready(config=config, evaluation_report_hash=evaluation_report_hash)
            config.enabled = True
            config.kill_switch_active = False
            config.status = "approved"
            config.activated_at = datetime.now(UTC)
            config.version += 1
            config.operation_id = operation_id
            await self._session.flush()
            return _config_ref(config)

    # 1. 输入：调用方传入的 self、actor、tenant_id、reason_code、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantExperienceConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantExperienceFeatureConfigRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def activate_kill_switch(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        reason_code: str,
        operation_id: UUID,
    ) -> TenantExperienceFeatureConfigRef:
        self._require_admin(actor, tenant_id)
        if not reason_code.strip():
            raise TenantExperienceConfigurationConflict("kill_switch_reason_required")
        async with self._transaction():
            config = await self._latest_config(tenant_id, lock=True)
            if config is None:
                config = TenantExperienceFeatureConfig(
                    tenant_id=tenant_id,
                    config_version_id=uuid4(),
                    enabled=False,
                    kill_switch_active=True,
                    status="created",
                    operation_id=operation_id,
                )
                self._session.add(config)
                await self._session.flush()
            await self._kill_switch.engage(
                actor=actor,
                scope=KillSwitchScope.FEATURE,
                feature_key=EXPERIENCE_FEATURE_KEY,
                reason=reason_code,
            )
            config.kill_switch_active = True
            config.version += 1
            config.operation_id = operation_id
            await self._session.flush()
            return _config_ref(config)

    # 1. 输入：调用方传入的 self、actor、tenant_id、reason_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantExperienceConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantExperienceFeatureConfigRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def request_kill_switch_restore(
        self, *, actor: AuthorizedActor, tenant_id: UUID, reason_code: str
    ) -> TenantExperienceFeatureConfigRef:
        self._require_admin(actor, tenant_id)
        async with self._transaction():
            config = await self._latest_config(tenant_id, lock=True)
            if config is None:
                raise TenantExperienceConfigurationConflict("experience_feature_config_not_found")
            state = await self._kill_switch.request_restore(
                actor=actor,
                scope=KillSwitchScope.FEATURE,
                feature_key=EXPERIENCE_FEATURE_KEY,
                reason=reason_code,
            )
            del state
            return _config_ref(config)

    # 1. 输入：调用方传入的 self、actor、tenant_id、reason_code、operation_id、evaluation_report_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantExperienceConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantExperienceFeatureConfigRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def restore_kill_switch(
        self,
        *,
        actor: AuthorizedActor,
        tenant_id: UUID,
        reason_code: str,
        operation_id: UUID,
        evaluation_report_hash: str | None = None,
    ) -> TenantExperienceFeatureConfigRef:
        self._require_admin(actor, tenant_id)
        async with self._transaction():
            config = await self._latest_config(tenant_id, lock=True)
            if config is None:
                raise TenantExperienceConfigurationConflict("experience_feature_config_not_found")
            if not config.enabled or config.status != "approved":
                raise TenantExperienceConfigurationConflict("experience_feature_not_approved")
            await self._assert_activation_ready(config=config, evaluation_report_hash=evaluation_report_hash)
            await self._kill_switch.restore(
                actor=actor,
                scope=KillSwitchScope.FEATURE,
                feature_key=EXPERIENCE_FEATURE_KEY,
                reason=reason_code,
            )
            config.kill_switch_active = False
            config.version += 1
            config.operation_id = operation_id
            await self._session.flush()
            return _config_ref(config)

    # 1. 输入：调用方传入的 self、actor、tenant_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 TenantExperienceConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantExperienceFeatureConfigRef | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_metadata(self, *, actor: AuthorizedActor, tenant_id: UUID) -> TenantExperienceFeatureConfigRef | None:
        self._require_admin(actor, tenant_id)
        config = await self._latest_config(tenant_id, lock=False)
        return _config_ref(config) if config is not None else None

    # 1. 输入：调用方传入的 self、config、evaluation_report_hash。
    # 2. 逻辑：断言必要前置条件，并遵守 TenantExperienceConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _assert_activation_ready(
        self, *, config: TenantExperienceFeatureConfig, evaluation_report_hash: str | None
    ) -> None:
        if config.evaluation_report_id is None or not config.configuration_hash:
            raise TenantExperienceConfigurationConflict("approved_evaluation_report_required")
        if evaluation_report_hash is None or len(evaluation_report_hash) != 64:
            raise TenantExperienceConfigurationConflict("approved_evaluation_report_hash_required")
        if config.evaluation_report_hash != evaluation_report_hash:
            raise TenantExperienceConfigurationConflict("evaluation_report_hash_mismatch")
        if not all(getattr(config, field) for field in self._REQUIRED_CONFIG_FIELDS):
            raise TenantExperienceConfigurationConflict("configuration_policy_references_incomplete")
        overdue = await self._session.scalar(
            select(ExperienceRescanJob.rescan_job_id)
            .where(
                ExperienceRescanJob.tenant_id == config.tenant_id,
                ExperienceRescanJob.status.in_(("pending", "retry_pending", "running")),
                ExperienceRescanJob.available_at <= datetime.now(UTC),
            )
            .limit(1)
        )
        if overdue is not None:
            raise TenantExperienceConfigurationConflict("overdue_experience_rescan")

    # 1. 输入：调用方传入的 self、tenant_id、lock。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantExperienceConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantExperienceFeatureConfig | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _latest_config(self, tenant_id: UUID, *, lock: bool) -> TenantExperienceFeatureConfig | None:
        query = (
            select(TenantExperienceFeatureConfig)
            .where(TenantExperienceFeatureConfig.tenant_id == tenant_id)
            .order_by(TenantExperienceFeatureConfig.created_at.desc())
        )
        if lock:
            query = query.with_for_update()
        result = await self._session.scalar(query.limit(1))
        return result if isinstance(result, TenantExperienceFeatureConfig) else None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TenantExperienceConfigurationService 所属的业务约束。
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

    # 1. 输入：调用方传入的 actor、tenant_id。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 TenantExperienceConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_admin(actor: AuthorizedActor, tenant_id: UUID) -> None:
        require_human_actor(actor)
        if actor.tenant_id != tenant_id:
            raise AuthorizationDenied("tenant scope is required")
        if HumanRole.SYSTEM_ADMINISTRATOR not in actor.roles or not has_base_permission(
            actor, Permission.EXPERIENCE_FEATURE_MANAGE
        ):
            raise AuthorizationDenied("an authorized system administrator is required")


# 1. 输入：调用方传入的 candidate_config、evaluation_report_id、evaluation_report_hash。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _configuration_hash(
    *,
    candidate_config: TenantExperienceFeatureConfigRef,
    evaluation_report_id: UUID,
    evaluation_report_hash: str,
) -> str:
    payload = {
        "config": candidate_config.model_dump(mode="json", exclude={"enabled", "kill_switch_active", "four_eyes_approval_id"}),
        "evaluation_report_id": str(evaluation_report_id),
        "evaluation_report_hash": evaluation_report_hash,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# 1. 输入：调用方传入的 config。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 TenantExperienceFeatureConfigRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _config_ref(config: TenantExperienceFeatureConfig) -> TenantExperienceFeatureConfigRef:
    return TenantExperienceFeatureConfigRef(
        tenant_id=config.tenant_id,
        config_version_id=config.config_version_id,
        enabled=config.enabled,
        kill_switch_active=config.kill_switch_active,
        privacy_detector_policy_id=config.privacy_detector_policy_id,
        generalization_policy_id=config.generalization_policy_id,
        reidentification_policy_id=config.reidentification_policy_id,
        generation_config_id=config.generation_config_id,
        cooling_off_policy_id=config.cooling_off_policy_id,
        rescan_policy_id=config.rescan_policy_id,
        retention_policy_id=config.retention_policy_id,
        retrieval_policy_id=config.retrieval_policy_id,
        quota_policy_id=config.quota_policy_id,
        four_eyes_approval_id=config.four_eyes_approval_id,
    )
