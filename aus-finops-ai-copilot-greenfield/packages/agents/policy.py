"""Policy Agent contract with bounded issue/date provenance validation."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.agent_output_types import (
    PolicyAgentOutput,
    PolicyIssueInput,
    PolicyIssueResult,
)
from packages.schemas.agent_types import AgentName, AgentNodeId, TrustedRunContext
from packages.schemas.context_types import ContextSectionKind, EphemeralAgentContext
from packages.schemas.retrieval_bundle_types import RetrievalBundleRef
from packages.schemas.retrieval_types import (
    RetrievalDomain,
    RetrievalGapCode,
    RetrievalPurpose,
)
from packages.schemas.tool_types import AgentToolName


class PolicyLoop(Protocol):
    # 1. 输入：调用方传入的 self、context、ephemeral_context、output_schema、allowed_tools。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 PolicyLoop 所属的业务约束。
    # 3. 输出：返回签名约定的 PolicyAgentOutput；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        output_schema: type[PolicyAgentOutput],
        allowed_tools: frozenset[AgentToolName],
    ) -> PolicyAgentOutput: ...


class PolicyBundleProvenance(BaseModel):
    """Trusted Plan 04 Bundle metadata for one Policy issue, without query or source text."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    issue_id: UUID
    bundle: RetrievalBundleRef
    searched_domains: frozenset[RetrievalDomain] = Field(min_length=1)


class PolicyBundleReader(Protocol):
    """Reads a finalized, PostgreSQL-validated Policy Bundle in trusted issue scope."""

    # 1. 输入：调用方传入的 self、context、issue_id、bundle_id。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 PolicyBundleReader 所属的业务约束。
    # 3. 输出：返回签名约定的 PolicyBundleProvenance | None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def read_for_issue(
        self,
        *,
        context: TrustedRunContext,
        issue_id: UUID,
        bundle_id: UUID,
    ) -> PolicyBundleProvenance | None: ...


_POLICY_DOMAINS = frozenset({RetrievalDomain.TENANT_POLICY, RetrievalDomain.OFFICIAL_POLICY})
_POLICY_REWRITE_REASONS = frozenset(
    {
        RetrievalGapCode.NO_CANDIDATES,
        RetrievalGapCode.INSUFFICIENT_COVERAGE,
        RetrievalGapCode.MISSING_APPLICABLE_POLICY,
    }
)
_POLICY_CONTEXT_KINDS = frozenset(
    {
        ContextSectionKind.ROLE_CONTRACT,
        ContextSectionKind.DURABLE_PROJECTION,
        ContextSectionKind.TRUSTED_SUMMARY,
        ContextSectionKind.RECENT_TURNS,
    }
)
_FORBIDDEN_POLICY_CONTEXT_BOUNDARIES = frozenset(
    {"case_attachment", "experience", "tenant_experience"}
)


class PolicyAgent:
    """Produces policy Evidence proposals but has no raw attachment, approval, or write access."""

    # 1. 输入：调用方传入的 self、loop。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 PolicyAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, *, loop: PolicyLoop) -> None:
        self._loop = loop

    # 1. 输入：调用方传入的 self、context、ephemeral_context、issues、bundle_reader。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 PolicyAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 PolicyAgentOutput；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        issues: tuple[PolicyIssueInput, ...],
        bundle_reader: PolicyBundleReader | None = None,
    ) -> PolicyAgentOutput:
        if context.agent is not AgentName.POLICY or context.node_id is not AgentNodeId.POLICY:
            raise ValueError("Policy Agent requires a trusted Policy context")
        if ephemeral_context.agent is not context.agent or ephemeral_context.manifest.agent is not context.agent:
            raise ValueError("Policy context projection does not match the trusted Agent")
        self._validate_context(ephemeral_context)
        if len({issue.issue_id for issue in issues}) != len(issues):
            raise ValueError("Policy issue IDs must be unique")
        output = await self._loop.run(
            context=context,
            ephemeral_context=ephemeral_context,
            output_schema=PolicyAgentOutput,
            allowed_tools=frozenset(
                {
                    AgentToolName.SEARCH_TENANT_POLICY,
                    AgentToolName.SEARCH_OFFICIAL_POLICY,
                    AgentToolName.GET_POLICY_VERSION,
                    AgentToolName.PROPOSE_POLICY_EVIDENCE,
                }
            ),
        )
        await self._validate_results(
            context=context,
            issues=issues,
            output=output,
            bundle_reader=bundle_reader,
        )
        return output

    # 1. 输入：调用方传入的 ephemeral_context。
    # 2. 逻辑：验证输入和业务约束，并遵守 PolicyAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @staticmethod
    def _validate_context(ephemeral_context: EphemeralAgentContext) -> None:
        for section in ephemeral_context.sections:
            if section.kind not in _POLICY_CONTEXT_KINDS:
                raise ValueError("Policy Agent accepts only structured policy issue context")
            if any(
                reference.source_boundary in _FORBIDDEN_POLICY_CONTEXT_BOUNDARIES
                for reference in section.references
            ):
                raise ValueError("Policy context cannot include Case attachments or experience")

    # 1. 输入：调用方传入的 context、issues、output、bundle_reader。
    # 2. 逻辑：验证输入和业务约束，并遵守 PolicyAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @staticmethod
    async def _validate_results(
        *,
        context: TrustedRunContext,
        issues: tuple[PolicyIssueInput, ...],
        output: PolicyAgentOutput,
        bundle_reader: PolicyBundleReader | None,
    ) -> None:
        expected = {issue.issue_id: issue for issue in issues}
        actual = {result.issue_id: result for result in output.issue_results}
        if set(actual) != set(expected):
            raise ValueError("Policy output must account for every requested issue exactly once")
        for issue_id, issue in expected.items():
            result = actual[issue_id]
            if result.applicability_date != issue.applicability_date:
                raise ValueError("Policy output cannot replace the trusted issue applicability date")
            if issue.applicability_date is None and not result.requires_human_review:
                raise ValueError("Policy output with an unknown date requires human review")
            await PolicyAgent._validate_retrieval_bundles(
                context=context,
                issue=issue,
                result=result,
                bundle_reader=bundle_reader,
            )

    # 1. 输入：调用方传入的 context、issue、result、bundle_reader。
    # 2. 逻辑：验证输入和业务约束，并遵守 PolicyAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @staticmethod
    async def _validate_retrieval_bundles(
        *,
        context: TrustedRunContext,
        issue: PolicyIssueInput,
        result: PolicyIssueResult,
        bundle_reader: PolicyBundleReader | None,
    ) -> None:
        bundle_ids = result.retrieval_bundle_ids
        if len(set(bundle_ids)) != len(bundle_ids):
            raise ValueError("Policy output cannot repeat a retrieval Bundle")
        if not bundle_ids:
            return
        if bundle_reader is None:
            raise ValueError("Policy retrieval Bundle validation requires a trusted reader")

        attempt_count = 0
        for bundle_id in bundle_ids:
            provenance = await bundle_reader.read_for_issue(
                context=context,
                issue_id=issue.issue_id,
                bundle_id=bundle_id,
            )
            if provenance is None or provenance.issue_id != issue.issue_id:
                raise ValueError("Policy retrieval Bundle does not belong to the issue")
            bundle = provenance.bundle
            if (
                bundle.bundle_id != bundle_id
                or bundle.purpose is not RetrievalPurpose.POLICY_ISSUE
                or (bundle.tenant_id, bundle.case_id, bundle.run_id, bundle.turn_id)
                != (context.tenant_id, context.case_id, context.run_id, context.turn_id)
            ):
                raise ValueError("Policy retrieval Bundle is outside the trusted Run scope")
            if not provenance.searched_domains.issubset(_POLICY_DOMAINS):
                raise ValueError("Policy retrieval Bundle contains a non-policy domain")
            attempt_count += len(bundle.attempts)
            if attempt_count > 2:
                raise ValueError("Policy issue cannot exceed two retrieval Attempts")
            for attempt in bundle.attempts:
                if attempt.attempt_number == 2:
                    rewrite_reason = attempt.rewrite_reason_code
                    if rewrite_reason is None:
                        raise ValueError("Policy rewrite requires a reason")
                    try:
                        reason = RetrievalGapCode(rewrite_reason)
                    except ValueError as error:
                        raise ValueError("Policy rewrite reason is not allowlisted") from error
                    if reason not in _POLICY_REWRITE_REASONS or reason not in result.gap_codes:
                        raise ValueError("Policy rewrite must inherit an allowlisted observed gap")
