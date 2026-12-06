"""Load and validate the immutable configuration bundle bound to an Agent Run."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.security import ConfigurationVersion
from packages.agent_harness.budgets import BudgetPolicyInvalid, effective_budget_limits
from packages.prompts.registry import PromptContractUnavailable, PromptRegistry
from packages.schemas.agent_types import AgentName, AgentNodeId, AgentRuntimeConfigurationRef
from packages.schemas.budget_types import BudgetLimits
from packages.schemas.model_types import ModelCallPolicy
from packages.schemas.tool_types import AgentToolName


class AgentConfigurationKey(StrEnum):
    GRAPH = "agent.graph.v1"
    PROMPT_BUNDLE = "agent.prompt_bundle.v1"
    MODEL_POLICY = "agent.model_policy.v1"
    BUDGET_POLICY = "agent.budget_policy.v1"
    CONTEXT_POLICY = "agent.context_policy.v1"
    TOOL_POLICY = "agent.tool_policy.v1"
    RUNTIME_ACTIVATION = "agent.runtime_activation.v1"


class AgentConfigurationInvalid(RuntimeError):
    """The active configuration bundle is incomplete, stale, or incompatible."""

    code = "agent_configuration_invalid"


class AgentGraphConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    graph_version: str = Field(min_length=1)
    agents: frozenset[AgentName]
    allowed_edges: tuple[tuple[AgentNodeId, AgentNodeId], ...]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：判断目标状态或关系是否存在，并遵守 AgentGraphConfiguration 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentGraphConfiguration；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @model_validator(mode="after")
    def has_exactly_the_six_agents_and_safe_draft_edges(self) -> AgentGraphConfiguration:
        if self.agents != frozenset(AgentName):
            raise ValueError("graph configuration must name exactly the six Agents")
        if not self.allowed_edges:
            raise ValueError("graph configuration must declare its allowed edges")
        if any(source is AgentNodeId.DRAFT and target is not AgentNodeId.COMPLIANCE
               for source, target in self.allowed_edges):
            raise ValueError("Draft graph edges must route directly to Compliance")
        return self


class AgentPromptBundleConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt_versions: dict[AgentName, str]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：判断目标状态或关系是否存在，并遵守 AgentPromptBundleConfiguration 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentPromptBundleConfiguration；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @model_validator(mode="after")
    def has_one_version_for_each_agent(self) -> AgentPromptBundleConfiguration:
        if set(self.prompt_versions) != set(AgentName):
            raise ValueError("prompt bundle must include every Agent")
        if any(not version for version in self.prompt_versions.values()):
            raise ValueError("prompt versions must not be empty")
        return self


class AgentModelPolicyConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    policies: tuple[ModelCallPolicy, ...]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：判断目标状态或关系是否存在，并遵守 AgentModelPolicyConfiguration 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentModelPolicyConfiguration；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @model_validator(mode="after")
    def has_one_policy_for_each_agent(self) -> AgentModelPolicyConfiguration:
        agents = tuple(policy.agent for policy in self.policies)
        if len(agents) != len(set(agents)) or set(agents) != set(AgentName):
            raise ValueError("model policy must include exactly one policy for every Agent")
        return self


class AgentBudgetPolicyConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    platform_limits: BudgetLimits
    tenant_limits: BudgetLimits

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentBudgetPolicyConfiguration 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentBudgetPolicyConfiguration；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @model_validator(mode="after")
    def tenant_limits_do_not_exceed_platform_limits(self) -> AgentBudgetPolicyConfiguration:
        if any(
            self.tenant_limits.values[dimension] > self.platform_limits.values[dimension]
            for dimension in self.platform_limits.values
        ):
            raise ValueError("tenant budget limits cannot exceed platform limits")
        try:
            effective_budget_limits(platform=self.platform_limits, tenant=self.tenant_limits)
        except BudgetPolicyInvalid as error:
            raise ValueError(str(error)) from error
        return self


class AgentContextPolicyConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_versions: dict[AgentName, str]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：判断目标状态或关系是否存在，并遵守 AgentContextPolicyConfiguration 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentContextPolicyConfiguration；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @model_validator(mode="after")
    def has_one_policy_for_each_agent(self) -> AgentContextPolicyConfiguration:
        if set(self.policy_versions) != set(AgentName):
            raise ValueError("context policy must include every Agent")
        if any(not version for version in self.policy_versions.values()):
            raise ValueError("context policy versions must not be empty")
        return self


class AgentToolPolicyConfiguration(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    allowlists: dict[AgentName, frozenset[AgentToolName]]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentToolPolicyConfiguration 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentToolPolicyConfiguration；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @model_validator(mode="after")
    def keeps_experience_out_of_facts_and_policy(self) -> AgentToolPolicyConfiguration:
        if set(self.allowlists) != set(AgentName):
            raise ValueError("tool policy must include every Agent")
        experience = AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES
        if experience in self.allowlists[AgentName.CASE_FACTS] or experience in self.allowlists[
            AgentName.POLICY
        ]:
            raise ValueError("Facts and Policy cannot receive the experience search tool")
        return self


_CONFIGURATION_SCHEMAS: Mapping[AgentConfigurationKey, type[BaseModel]] = {
    AgentConfigurationKey.GRAPH: AgentGraphConfiguration,
    AgentConfigurationKey.PROMPT_BUNDLE: AgentPromptBundleConfiguration,
    AgentConfigurationKey.MODEL_POLICY: AgentModelPolicyConfiguration,
    AgentConfigurationKey.BUDGET_POLICY: AgentBudgetPolicyConfiguration,
    AgentConfigurationKey.CONTEXT_POLICY: AgentContextPolicyConfiguration,
    AgentConfigurationKey.TOOL_POLICY: AgentToolPolicyConfiguration,
}


class LoadedAgentConfigurationBundle(BaseModel):
    """Reference-only immutable configuration evidence for one Run."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    refs: AgentRuntimeConfigurationRef
    records: Mapping[AgentConfigurationKey, ConfigurationVersion]


class AgentConfigurationService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、graph_configuration_id、prompt_bundle_id、model_policy_id、budget_policy_id、context_policy_id、tool_policy_id、capability_activation_id、declared_bundle_hash。
    # 2. 逻辑：加载持久化或外部数据，并遵守 AgentConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 LoadedAgentConfigurationBundle；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def load_bundle(
        self,
        *,
        tenant_id: UUID,
        graph_configuration_id: UUID,
        prompt_bundle_id: UUID,
        model_policy_id: UUID,
        budget_policy_id: UUID,
        context_policy_id: UUID,
        tool_policy_id: UUID,
        capability_activation_id: UUID,
        declared_bundle_hash: str,
    ) -> LoadedAgentConfigurationBundle:
        ids = {
            AgentConfigurationKey.GRAPH: graph_configuration_id,
            AgentConfigurationKey.PROMPT_BUNDLE: prompt_bundle_id,
            AgentConfigurationKey.MODEL_POLICY: model_policy_id,
            AgentConfigurationKey.BUDGET_POLICY: budget_policy_id,
            AgentConfigurationKey.CONTEXT_POLICY: context_policy_id,
            AgentConfigurationKey.TOOL_POLICY: tool_policy_id,
        }
        records = await self._load_records(tenant_id=tenant_id, ids=ids)
        actual_hash = agent_configuration_bundle_hash(records)
        if declared_bundle_hash != actual_hash:
            raise AgentConfigurationInvalid()
        refs = AgentRuntimeConfigurationRef(
            graph_configuration_id=graph_configuration_id,
            prompt_bundle_id=prompt_bundle_id,
            model_policy_id=model_policy_id,
            budget_policy_id=budget_policy_id,
            context_policy_id=context_policy_id,
            tool_policy_id=tool_policy_id,
            capability_activation_id=capability_activation_id,
            bundle_hash=actual_hash,
        )
        return LoadedAgentConfigurationBundle(refs=refs, records=records)

    # 1. 输入：调用方传入的 self、tenant_id、ids。
    # 2. 逻辑：加载持久化或外部数据，并遵守 AgentConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[AgentConfigurationKey, ConfigurationVersion]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_records(
        self,
        *,
        tenant_id: UUID,
        ids: Mapping[AgentConfigurationKey, UUID],
    ) -> dict[AgentConfigurationKey, ConfigurationVersion]:
        records = await self._session.scalars(
            select(ConfigurationVersion)
            .where(ConfigurationVersion.configuration_version_id.in_(tuple(ids.values())))
            .with_for_update()
        )
        by_id = {record.configuration_version_id: record for record in records}
        loaded: dict[AgentConfigurationKey, ConfigurationVersion] = {}
        for key, configuration_id in ids.items():
            record = by_id.get(configuration_id)
            if (
                record is None
                or record.tenant_id != tenant_id
                or record.key != key.value
                or record.schema_version != "v1"
                or record.status != "approved"
            ):
                raise AgentConfigurationInvalid()
            schema = _CONFIGURATION_SCHEMAS[key]
            try:
                parsed = schema.model_validate(record.payload)
            except ValidationError as error:
                raise AgentConfigurationInvalid() from error
            if key is AgentConfigurationKey.PROMPT_BUNDLE:
                self._require_installed_prompt_contracts(parsed)
            loaded[key] = record
        return loaded

    # 1. 输入：调用方传入的 parsed。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 AgentConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_installed_prompt_contracts(parsed: BaseModel) -> None:
        if not isinstance(parsed, AgentPromptBundleConfiguration):
            raise AssertionError("Prompt bundle configuration schema was not applied")
        registry = PromptRegistry()
        try:
            for agent, version in parsed.prompt_versions.items():
                registry.resolve(agent=agent, approved_version=version)
        except PromptContractUnavailable as error:
            raise AgentConfigurationInvalid() from error


# 1. 输入：调用方传入的 records。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def agent_configuration_bundle_hash(
    records: Mapping[AgentConfigurationKey, ConfigurationVersion],
) -> str:
    """Hash stable configuration identifiers and stored payload hashes, never their contents."""
    if set(records) != set(_CONFIGURATION_SCHEMAS):
        raise AgentConfigurationInvalid()
    payload = [
        {
            "key": key.value,
            "configuration_version_id": str(records[key].configuration_version_id),
            "payload_hash": records[key].payload_hash,
        }
        for key in sorted(records, key=lambda item: item.value)
    ]
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()
