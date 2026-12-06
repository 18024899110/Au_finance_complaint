"""Fail-closed Tool handlers for domains intentionally deferred beyond Plan 05."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from packages.schemas.agent_types import TrustedRunContext
from packages.schemas.tool_types import AgentToolName, ToolExecutionResult


class NoArguments(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CapabilityNotActivePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    reason_code: str


@dataclass(frozen=True, slots=True)
class CapabilityNotActiveTool:
    """Returns a typed non-success result without creating placeholder domain records."""

    name: AgentToolName
    reason_code: str
    input_schema: type[BaseModel] = NoArguments
    output_schema: type[BaseModel] = CapabilityNotActivePayload

    # 1. 输入：调用方传入的 self、context、validated_arguments。
    # 2. 逻辑：执行受控的后台工作，并遵守 CapabilityNotActiveTool 所属的业务约束。
    # 3. 输出：返回签名约定的 ToolExecutionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def execute(
        self, *, context: TrustedRunContext, validated_arguments: BaseModel
    ) -> ToolExecutionResult:
        del context, validated_arguments
        payload = {"reason_code": self.reason_code}
        return ToolExecutionResult(
            call_id=uuid4(),
            tool_name=self.name,
            status="capability_not_active",
            untrusted_payload=payload,
            output_fingerprint=_fingerprint(payload),
        )

PLAN06_DISABLED_TOOLS = frozenset(
    {
        AgentToolName.READ_DRAFT_DIFF,
        AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES,
        AgentToolName.READ_ALLOWED_EVIDENCE,
        AgentToolName.READ_POLICY_EVIDENCE,
        AgentToolName.CREATE_DRAFT_CANDIDATE,
        AgentToolName.READ_FULL_DRAFT_BUNDLE,
        AgentToolName.READ_USED_EXPERIENCE_REFERENCES,
        AgentToolName.RUN_DETERMINISTIC_CHECKS,
        AgentToolName.PROPOSE_FINDINGS,
    }
)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[CapabilityNotActiveTool, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def plan05_disabled_handlers() -> tuple[CapabilityNotActiveTool, ...]:
    return tuple(
        CapabilityNotActiveTool(name=name, reason_code="capability_not_active")
        for name in sorted(PLAN06_DISABLED_TOOLS, key=str)
    )


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _fingerprint(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
