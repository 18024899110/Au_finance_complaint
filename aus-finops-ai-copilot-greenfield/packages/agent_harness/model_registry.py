"""Approved target registry for the Agent Model Gateway."""

from __future__ import annotations

from collections.abc import Mapping

from packages.schemas.model_types import (
    ApprovedModelTarget,
    ModelCallPolicy,
    StructuredModelProvider,
)


class ModelTargetNotApproved(PermissionError):
    """A call tried to use a target outside its immutable Agent policy."""


class ModelProviderNotConfigured(LookupError):
    """No Worker provider adapter was registered for an approved target."""


class ApprovedModelRegistry:
    """Maps only configuration-versioned targets to Worker-owned provider adapters."""

    # 1. 输入：调用方传入的 self、providers。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ApprovedModelRegistry 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, providers: Mapping[str, StructuredModelProvider]) -> None:
        self._providers = dict(providers)

    # 1. 输入：调用方传入的 self、call_policy、target。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ApprovedModelRegistry 所属的业务约束。
    # 3. 输出：返回签名约定的 StructuredModelProvider；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def provider_for(
        self, *, call_policy: ModelCallPolicy, target: ApprovedModelTarget
    ) -> StructuredModelProvider:
        if target not in {call_policy.primary, call_policy.fallback}:
            raise ModelTargetNotApproved("model target is not approved for this Agent")
        provider = self._providers.get(str(target.configuration_version_id))
        if provider is None:
            raise ModelProviderNotConfigured("approved model provider is not configured")
        return provider
