"""Fail-closed placeholder until an evaluated provider and secret adapter are approved."""

from __future__ import annotations

from pydantic import BaseModel

from packages.agent_harness.model_gateway import ModelProviderFailure
from packages.schemas.context_types import EphemeralAgentContext
from packages.schemas.model_types import (
    ApprovedModelTarget,
    ModelFailureCode,
    ModelUsage,
)


class DisabledModelProvider:
    """Production composition must replace this with an approved secret-owning adapter."""

    # 1. 输入：调用方传入的 self、target、system_contract、untrusted_context、output_schema、timeout_ms、max_output_tokens。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 DisabledModelProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[BaseModel, ModelUsage]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def invoke(
        self,
        *,
        target: ApprovedModelTarget,
        system_contract: str,
        untrusted_context: EphemeralAgentContext,
        output_schema: type[BaseModel],
        timeout_ms: int,
        max_output_tokens: int,
    ) -> tuple[BaseModel, ModelUsage]:
        del target, system_contract, untrusted_context, output_schema, timeout_ms, max_output_tokens
        raise ModelProviderFailure(ModelFailureCode.CONFIGURATION_INVALID)
