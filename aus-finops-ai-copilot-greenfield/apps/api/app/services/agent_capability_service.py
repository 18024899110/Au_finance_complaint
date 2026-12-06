"""Loads one immutable, fail-closed Agent capability snapshot for a Run."""

import hashlib
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.security import ActiveConfiguration, ConfigurationVersion
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.agent_configuration_service import (
    AgentConfigurationInvalid,
    AgentConfigurationService,
)
from apps.api.app.services.kill_switch_service import KillSwitchService
from packages.agent_harness.capability_gate import (
    AgentCapability,
    AgentCapabilityUnavailable,
    CapabilitySnapshot,
    RuntimeActivationEvidence,
    require_interactive_capabilities,
    require_plan06_activation_evidence,
)
from packages.schemas.runtime_state import TurnType

RUNTIME_ACTIVATION_KEY = "agent.runtime_activation.v1"


class RuntimeActivationPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    active_capabilities: frozenset[AgentCapability]
    graph_configuration_id: UUID
    prompt_bundle_id: UUID
    model_policy_id: UUID
    budget_policy_id: UUID
    context_policy_id: UUID
    tool_policy_id: UUID
    bundle_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    activation_evidence: RuntimeActivationEvidence | None = None


class AgentCapabilityService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentCapabilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 AgentCapabilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 CapabilitySnapshot；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def require_interactive_snapshot(self, *, tenant_id: UUID) -> CapabilitySnapshot:
        active = await self._session.scalar(
            select(ActiveConfiguration)
            .where(
                ActiveConfiguration.tenant_id == tenant_id,
                ActiveConfiguration.key == RUNTIME_ACTIVATION_KEY,
            )
        )
        if active is None:
            raise LookupError("agent_harness_inactive")
        record = await self._session.get(ConfigurationVersion, active.configuration_version_id)
        if record is None or record.schema_version != "v1" or record.status != "approved":
            raise LookupError("agent_harness_inactive")
        try:
            payload = RuntimeActivationPayload.model_validate(record.payload)
            bundle = await AgentConfigurationService(self._session).load_bundle(
                tenant_id=tenant_id,
                graph_configuration_id=payload.graph_configuration_id,
                prompt_bundle_id=payload.prompt_bundle_id,
                model_policy_id=payload.model_policy_id,
                budget_policy_id=payload.budget_policy_id,
                context_policy_id=payload.context_policy_id,
                tool_policy_id=payload.tool_policy_id,
                capability_activation_id=record.configuration_version_id,
                declared_bundle_hash=payload.bundle_hash,
            )
            await KillSwitchService(self._session, SecurityRepository(self._session)).require_enabled(
                tenant_id=tenant_id, feature_key="agent_harness"
            )
            snapshot = CapabilitySnapshot(
                activation_id=record.configuration_version_id,
                active=payload.active_capabilities,
                configuration_refs=bundle.refs,
                snapshot_hash=_snapshot_hash(record.configuration_version_id, record.payload_hash),
                activation_evidence=payload.activation_evidence,
            )
            require_interactive_capabilities(snapshot)
            require_plan06_activation_evidence(snapshot)
        except (AgentCapabilityUnavailable, AgentConfigurationInvalid, AuthorizationDenied, ValueError) as error:
            raise LookupError("agent_harness_inactive") from error
        return snapshot

    # 1. 输入：调用方传入的 self、actor、case_id、turn_type。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentCapabilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 CapabilitySnapshot；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def snapshot_for_turn(
        self,
        *,
        actor: AuthorizedActor,
        case_id: UUID,
        turn_type: TurnType,
    ) -> CapabilitySnapshot:
        """Load one tenant-scoped snapshot from trusted admission context only."""
        del case_id, turn_type
        return await self.require_interactive_snapshot(tenant_id=actor.tenant_id)


# 1. 输入：调用方传入的 configuration_id、payload_hash。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _snapshot_hash(configuration_id: UUID, payload_hash: str) -> str:
    material = f"{configuration_id}:{payload_hash}".encode("ascii")
    return hashlib.sha256(material).hexdigest()
