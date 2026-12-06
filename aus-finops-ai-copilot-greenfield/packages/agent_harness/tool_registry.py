"""Immutable Agent-to-tool allowlists and typed handler registration."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from pydantic import BaseModel

from packages.schemas.agent_types import AgentName, TrustedRunContext
from packages.schemas.tool_types import AgentToolName, ToolExecutionResult


class ToolNotAllowedError(PermissionError):
    """The static Agent contract does not permit the requested tool."""


class ToolNotRegisteredError(LookupError):
    """A permitted tool has no active domain implementation."""


class TypedToolHandler(Protocol):
    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 TypedToolHandler 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentToolName；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @property
    def name(self) -> AgentToolName: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 TypedToolHandler 所属的业务约束。
    # 3. 输出：返回签名约定的 type[BaseModel]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @property
    def input_schema(self) -> type[BaseModel]: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 TypedToolHandler 所属的业务约束。
    # 3. 输出：返回签名约定的 type[BaseModel]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @property
    def output_schema(self) -> type[BaseModel]: ...

    # 1. 输入：调用方传入的 self、context、validated_arguments。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 TypedToolHandler 所属的业务约束。
    # 3. 输出：返回签名约定的 ToolExecutionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def execute(
        self, *, context: TrustedRunContext, validated_arguments: BaseModel
    ) -> ToolExecutionResult: ...


BASE_TOOL_ALLOWLIST: dict[AgentName, frozenset[AgentToolName]] = {
    AgentName.SUPERVISOR: frozenset(
        {AgentToolName.READ_RUN_SUMMARY, AgentToolName.REQUEST_INTERRUPT}
    ),
    AgentName.CASE_FACTS: frozenset(
        {
            AgentToolName.LIST_CASE_SOURCES,
            AgentToolName.READ_CASE_SOURCE_BATCH,
            AgentToolName.SEARCH_CURRENT_CASE,
            AgentToolName.PROPOSE_EVIDENCE_CHANGES,
            AgentToolName.QUERY_STRUCTURED_DATA,
        }
    ),
    AgentName.POLICY: frozenset(
        {
            AgentToolName.SEARCH_TENANT_POLICY,
            AgentToolName.SEARCH_OFFICIAL_POLICY,
            AgentToolName.GET_POLICY_VERSION,
            AgentToolName.PROPOSE_POLICY_EVIDENCE,
        }
    ),
    AgentName.CASE_QA: frozenset(
        {
            AgentToolName.READ_CASE_PROJECTION,
            AgentToolName.READ_EVIDENCE,
            AgentToolName.READ_DRAFT_DIFF,
            AgentToolName.SEARCH_CURRENT_CASE_READONLY,
            AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES,
        }
    ),
    AgentName.DRAFT: frozenset(
        {
            AgentToolName.READ_ALLOWED_EVIDENCE,
            AgentToolName.READ_POLICY_EVIDENCE,
            AgentToolName.CREATE_DRAFT_CANDIDATE,
            AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES,
        }
    ),
    AgentName.COMPLIANCE: frozenset(
        {
            AgentToolName.READ_FULL_DRAFT_BUNDLE,
            AgentToolName.READ_USED_EXPERIENCE_REFERENCES,
            AgentToolName.RUN_DETERMINISTIC_CHECKS,
            AgentToolName.PROPOSE_FINDINGS,
        }
    ),
}


class AgentToolRegistry:
    # 1. 输入：调用方传入的 self、handlers。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 AgentToolRegistry 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, handlers: Iterable[TypedToolHandler]) -> None:
        registered = tuple(handlers)
        self._handlers = {handler.name: handler for handler in registered}
        if len(self._handlers) != len(registered):
            raise ValueError("tool handlers must not register the same tool twice")

    # 1. 输入：调用方传入的 self、context、tool_name。
    # 2. 逻辑：解析并确定领域结论，并遵守 AgentToolRegistry 所属的业务约束。
    # 3. 输出：返回签名约定的 TypedToolHandler；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def resolve(self, *, context: TrustedRunContext, tool_name: AgentToolName) -> TypedToolHandler:
        if tool_name not in BASE_TOOL_ALLOWLIST[context.agent]:
            raise ToolNotAllowedError(f"tool {tool_name.value} is not allowed for {context.agent.value}")
        handler = self._handlers.get(tool_name)
        if handler is None:
            raise ToolNotRegisteredError(f"tool {tool_name.value} is not active")
        return handler
