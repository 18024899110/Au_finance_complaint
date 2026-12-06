"""Deterministic assembly of ephemeral Agent contexts from already-authorized sections."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.agent_harness.context_manifest import BuiltContextManifest, build_context_manifest
from packages.schemas.agent_output_types import PolicyIssueInput
from packages.schemas.agent_types import AgentDomainResultRef, AgentName, TrustedRunContext
from packages.schemas.context_types import (
    ContextSectionKind,
    EphemeralAgentContext,
    EphemeralContextSection,
)


class ContextBudgetExceeded(RuntimeError):
    """The configured complete-section budget cannot fit the authorized context."""


class ContextBuildRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: AgentName
    prompt_bundle_id: UUID
    context_policy_id: UUID
    tokenizer_version: str = Field(min_length=1)
    token_limit: int = Field(ge=1)
    sections: tuple[EphemeralContextSection, ...]
    allow_experience: bool = False


class AgentContextRequest(BaseModel):
    """Trusted inputs for one ephemeral Agent-context hydration.

    The values in this DTO are references or server-created scope.  Text is deliberately loaded
    only by the hydration service and is never a field on this request.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    context: TrustedRunContext
    turn_message_id: UUID
    domain_refs: tuple[AgentDomainResultRef, ...] = ()
    retrieval_bundle_ids: tuple[UUID, ...] = ()
    policy_issues: tuple[PolicyIssueInput, ...] = ()
    token_limit: int = Field(ge=1)


class BuiltAgentContext(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    context: EphemeralAgentContext
    manifest: BuiltContextManifest


class ContextBuilder:
    """Does not select sources or tokenize text: both remain approved-provider responsibilities."""

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：组装上下文、请求或领域对象，并遵守 ContextBuilder 所属的业务约束。
    # 3. 输出：返回签名约定的 BuiltAgentContext；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def build(self, *, request: ContextBuildRequest) -> BuiltAgentContext:
        if any(
            section.kind is ContextSectionKind.NON_AUTHORITATIVE_EXPERIENCE
            for section in request.sections
        ) and not request.allow_experience:
            raise PermissionError("historical experience context is not active")
        total_tokens = sum(section.token_count for section in request.sections)
        if total_tokens > request.token_limit:
            raise ContextBudgetExceeded("complete authorized context exceeds the configured token budget")
        manifest = build_context_manifest(
            agent=request.agent,
            prompt_bundle_id=request.prompt_bundle_id,
            context_policy_id=request.context_policy_id,
            tokenizer_version=request.tokenizer_version,
            sections=request.sections,
        )
        return BuiltAgentContext(
            context=EphemeralAgentContext(
                agent=request.agent,
                sections=request.sections,
                total_tokens=total_tokens,
                manifest=manifest.ref,
            ),
            manifest=manifest,
        )
