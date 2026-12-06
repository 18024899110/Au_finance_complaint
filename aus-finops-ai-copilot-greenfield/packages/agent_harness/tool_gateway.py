"""Scoped, typed, budgeted Agent tool execution."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from typing import Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from packages.agent_harness.tool_registry import AgentToolRegistry
from packages.schemas.agent_types import TrustedRunContext
from packages.schemas.tool_types import AgentToolCall, AgentToolName, ToolExecutionResult


class ToolBudgetExceeded(RuntimeError):
    pass


class ToolCallCancelled(RuntimeError):
    pass


class ToolCallTimedOut(TimeoutError):
    pass


class ToolBudget(Protocol):
    # 1. 输入：调用方传入的 self、context、call_id、tool_name。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ToolBudget 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def reserve(
        self, *, context: TrustedRunContext, call_id: UUID, tool_name: AgentToolName
    ) -> bool: ...


class ToolCancellation(Protocol):
    # 1. 输入：调用方传入的 self、context。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 ToolCancellation 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def is_cancelled(self, *, context: TrustedRunContext) -> bool: ...


class ToolAudit(Protocol):
    # 1. 输入：调用方传入的 self、context、call_id、tool_name、input_schema_name、output_schema_name、argument_fingerprint、policy。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ToolAudit 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def started(
        self,
        *,
        context: TrustedRunContext,
        call_id: UUID,
        tool_name: AgentToolName,
        input_schema_name: str,
        output_schema_name: str,
        argument_fingerprint: str,
        policy: ToolGatewayPolicy,
    ) -> None: ...

    # 1. 输入：调用方传入的 self、context、call_id、result、failure_code。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ToolAudit 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def finished(
        self,
        *,
        context: TrustedRunContext,
        call_id: UUID,
        result: ToolExecutionResult,
        failure_code: str | None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class ToolGatewayPolicy:
    tool_configuration_id: UUID
    timeout_ms: int

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ToolGatewayPolicy 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __post_init__(self) -> None:
        if self.timeout_ms < 1:
            raise ValueError("tool timeout must be positive")


class ToolGateway:
    # 1. 输入：调用方传入的 self、registry、budget、cancellation、audit、policy。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ToolGateway 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(
        self,
        *,
        registry: AgentToolRegistry,
        budget: ToolBudget,
        cancellation: ToolCancellation,
        audit: ToolAudit,
        policy: ToolGatewayPolicy,
    ) -> None:
        self._registry = registry
        self._budget = budget
        self._cancellation = cancellation
        self._audit = audit
        self._policy = policy

    # 1. 输入：调用方传入的 self、context、call。
    # 2. 逻辑：通过受控网关调用模型或工具，并遵守 ToolGateway 所属的业务约束。
    # 3. 输出：返回签名约定的 ToolExecutionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def invoke(
        self, *, context: TrustedRunContext, call: AgentToolCall
    ) -> ToolExecutionResult:
        tool_context = _tool_context(context=context, call_id=call.call_id)
        handler = self._registry.resolve(context=tool_context, tool_name=call.tool_name)
        arguments = handler.input_schema.model_validate(call.arguments)
        if await self._cancellation.is_cancelled(context=tool_context):
            raise ToolCallCancelled("Run cancellation was requested")
        if not await self._budget.reserve(
            context=tool_context, call_id=call.call_id, tool_name=call.tool_name
        ):
            raise ToolBudgetExceeded("tool call budget is exhausted")
        await self._audit.started(
            context=tool_context,
            call_id=call.call_id,
            tool_name=call.tool_name,
            input_schema_name=handler.input_schema.__name__,
            output_schema_name=handler.output_schema.__name__,
            argument_fingerprint=_fingerprint(arguments.model_dump(mode="json")),
            policy=self._policy,
        )
        try:
            result = await asyncio.wait_for(
                handler.execute(context=tool_context, validated_arguments=arguments),
                timeout=self._policy.timeout_ms / 1000,
            )
            if result.tool_name is not call.tool_name:
                raise ValueError("tool handler returned a result for another tool")
            if result.status == "completed":
                try:
                    handler.output_schema.model_validate(result.untrusted_payload)
                except ValueError as error:
                    raise ValueError("tool output does not match its output schema") from error
            trusted_result = result.model_copy(
                update={
                    "call_id": call.call_id,
                    "output_fingerprint": _fingerprint(result.untrusted_payload),
                }
            )
        except TimeoutError as error:
            failed = _failed_result(call=call)
            await self._audit.finished(
                context=tool_context, call_id=call.call_id, result=failed, failure_code="timeout"
            )
            raise ToolCallTimedOut("tool execution timed out") from error
        except Exception:
            failed = _failed_result(call=call)
            await self._audit.finished(
                context=tool_context,
                call_id=call.call_id,
                result=failed,
                failure_code="tool_execution_failed",
            )
            raise
        await self._audit.finished(
            context=tool_context, call_id=call.call_id, result=trusted_result, failure_code=None
        )
        return trusted_result


# 1. 输入：调用方传入的 call。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ToolExecutionResult；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _failed_result(*, call: AgentToolCall) -> ToolExecutionResult:
    return ToolExecutionResult(
        call_id=call.call_id,
        tool_name=call.tool_name,
        status="failed",
        output_fingerprint=_fingerprint(None),
    )


# 1. 输入：调用方传入的 context、call_id。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 TrustedRunContext；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _tool_context(*, context: TrustedRunContext, call_id: UUID) -> TrustedRunContext:
    """Give each Tool call a stable child operation ID for domain-service idempotency."""
    operation_id = uuid5(NAMESPACE_URL, f"agent-tool:{context.operation_id}:{call_id}")
    return context.model_copy(update={"operation_id": operation_id})


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _fingerprint(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
