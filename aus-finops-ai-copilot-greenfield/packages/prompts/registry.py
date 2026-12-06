"""Immutable, versioned prompt contracts for the fixed six-Agent harness."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from packages.prompts.agents import case_facts, case_qa, compliance, draft, policy, supervisor
from packages.schemas.agent_types import AgentName


class PromptContractUnavailable(LookupError):
    """The approved configuration references a Prompt contract that is not installed."""


@dataclass(frozen=True, slots=True)
class PromptContract:
    agent: AgentName
    version: str
    system_contract: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 PromptContract 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("Prompt contract version is required")
        if not self.system_contract.strip():
            raise ValueError("Prompt contract text is required")


class PromptRegistry:
    """Resolve static role contracts; never interpolate untrusted request or source text."""

    # 1. 输入：调用方传入的 self、contracts。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 PromptRegistry 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def __init__(self, contracts: Mapping[AgentName, PromptContract] | None = None) -> None:
        installed = dict(contracts or DEFAULT_PROMPT_CONTRACTS)
        if set(installed) != set(AgentName):
            raise ValueError("Prompt registry must contain exactly the six Agents")
        if any(contract.agent is not agent for agent, contract in installed.items()):
            raise ValueError("Prompt contract Agent key does not match its contract")
        self._contracts = MappingProxyType(installed)

    # 1. 输入：调用方传入的 self、agent、approved_version。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 PromptRegistry 所属的业务约束。
    # 3. 输出：返回签名约定的 PromptContract；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def resolve(self, *, agent: AgentName, approved_version: str) -> PromptContract:
        contract = self._contracts.get(agent)
        if contract is None or contract.version != approved_version:
            raise PromptContractUnavailable("approved Prompt contract is unavailable")
        return contract


DEFAULT_PROMPT_CONTRACTS: Mapping[AgentName, PromptContract] = MappingProxyType(
    {
        AgentName.SUPERVISOR: PromptContract(
            agent=AgentName.SUPERVISOR, version="v1", system_contract=supervisor.SYSTEM_CONTRACT
        ),
        AgentName.CASE_FACTS: PromptContract(
            agent=AgentName.CASE_FACTS, version="v1", system_contract=case_facts.SYSTEM_CONTRACT
        ),
        AgentName.POLICY: PromptContract(
            agent=AgentName.POLICY, version="v1", system_contract=policy.SYSTEM_CONTRACT
        ),
        AgentName.CASE_QA: PromptContract(
            agent=AgentName.CASE_QA, version="v1", system_contract=case_qa.SYSTEM_CONTRACT
        ),
        AgentName.DRAFT: PromptContract(
            agent=AgentName.DRAFT, version="v1", system_contract=draft.SYSTEM_CONTRACT
        ),
        AgentName.COMPLIANCE: PromptContract(
            agent=AgentName.COMPLIANCE, version="v1", system_contract=compliance.SYSTEM_CONTRACT
        ),
    }
)
