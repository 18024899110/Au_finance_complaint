"""Fail-closed runtime gate for the optional tenant-experience domain."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.experience_operations import TenantExperienceFeatureConfig
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.services.kill_switch_service import KillSwitchService

EXPERIENCE_FEATURE_KEY = "tenant_historical_experience"


class ExperienceFeatureUnavailable(RuntimeError):
    """No approved, healthy tenant configuration permits this optional domain."""


class ExperienceFeatureGate:
    """Centralize runtime checks without creating or enabling a feature configuration.

    The configuration workflow is intentionally separate. This gate only proves that an already
    approved configuration is complete and that no platform-level emergency stop is active.
    """

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceFeatureGate 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._kill_switch = KillSwitchService(session, SecurityRepository(session))

    # 1. 输入：调用方传入的 self、tenant_id、retrieval_config_version。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 ExperienceFeatureGate 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantExperienceFeatureConfig；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def require_retrieval_enabled(
        self, *, tenant_id: UUID, retrieval_config_version: str
    ) -> TenantExperienceFeatureConfig:
        try:
            await self._kill_switch.require_enabled(
                tenant_id=tenant_id, feature_key=EXPERIENCE_FEATURE_KEY
            )
        except AuthorizationDenied as error:
            raise ExperienceFeatureUnavailable("experience_kill_switch_active") from error

        config = await self._session.scalar(
            select(TenantExperienceFeatureConfig)
            .where(
                TenantExperienceFeatureConfig.tenant_id == tenant_id,
                TenantExperienceFeatureConfig.enabled.is_(True),
                TenantExperienceFeatureConfig.kill_switch_active.is_(False),
                TenantExperienceFeatureConfig.status == "approved",
            )
            .order_by(TenantExperienceFeatureConfig.created_at.desc())
        )
        if (
            config is None
            or not retrieval_config_version
            or not _has_required_policy_references(config)
            or config.evaluation_report_id is None
            or not config.evaluation_report_hash
            or len(config.evaluation_report_hash) != 64
            or not config.configuration_hash
        ):
            raise ExperienceFeatureUnavailable("experience_feature_not_approved")
        return config


# 1. 输入：调用方传入的 config。
# 2. 逻辑：判断目标状态或关系是否存在，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _has_required_policy_references(config: TenantExperienceFeatureConfig) -> bool:
    return all(
        (
            config.privacy_detector_policy_id,
            config.generalization_policy_id,
            config.reidentification_policy_id,
            config.generation_config_id,
            config.cooling_off_policy_id,
            config.rescan_policy_id,
            config.retention_policy_id,
            config.retrieval_policy_id,
            config.quota_policy_id,
            config.four_eyes_approval_id,
        )
    )
