"""Case Facts Agent contract with deterministic full-scan coverage checks."""

from __future__ import annotations

from typing import Protocol

from packages.schemas.agent_output_types import CaseFactsAgentOutput, FactScanManifest
from packages.schemas.agent_types import (
    AgentName,
    AgentNodeId,
    AgentResultStatus,
    TrustedRunContext,
)
from packages.schemas.context_types import EphemeralAgentContext
from packages.schemas.tool_types import AgentToolName


class CaseFactsLoop(Protocol):
    # 1. 输入：调用方传入的 self、context、ephemeral_context、output_schema、allowed_tools。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 CaseFactsLoop 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseFactsAgentOutput；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        output_schema: type[CaseFactsAgentOutput],
        allowed_tools: frozenset[AgentToolName],
    ) -> CaseFactsAgentOutput: ...


class CaseFactsAgent:
    """Produces an ephemeral Evidence proposal; only a Domain Service can materialize it."""

    # 1. 输入：调用方传入的 self、loop。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 CaseFactsAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, *, loop: CaseFactsLoop) -> None:
        self._loop = loop

    # 1. 输入：调用方传入的 self、context、ephemeral_context、scan。
    # 2. 逻辑：运行受控的 Agent 或处理单元，并遵守 CaseFactsAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseFactsAgentOutput；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        scan: FactScanManifest,
    ) -> CaseFactsAgentOutput:
        if context.agent is not AgentName.CASE_FACTS or context.node_id is not AgentNodeId.CASE_FACTS:
            raise ValueError("Case Facts Agent requires a trusted Case Facts context")
        if (scan.tenant_id, scan.case_id, scan.run_id) != (
            context.tenant_id,
            context.case_id,
            context.run_id,
        ):
            raise ValueError("Facts scan is outside the trusted Run scope")
        if scan.status not in {"open", "processing"}:
            raise ValueError("Facts scan is not available for extraction")
        if (
            ephemeral_context.agent is not context.agent
            or ephemeral_context.manifest.agent is not context.agent
        ):
            raise ValueError("Case Facts context projection does not match the trusted Agent")
        output = await self._loop.run(
            context=context,
            ephemeral_context=ephemeral_context,
            output_schema=CaseFactsAgentOutput,
            allowed_tools=frozenset(
                {
                    AgentToolName.LIST_CASE_SOURCES,
                    AgentToolName.READ_CASE_SOURCE_BATCH,
                    AgentToolName.SEARCH_CURRENT_CASE,
                    AgentToolName.PROPOSE_EVIDENCE_CHANGES,
                    AgentToolName.QUERY_STRUCTURED_DATA,
                }
            ),
        )
        self._validate_coverage(scan=scan, output=output)
        return output

    # 1. 输入：调用方传入的 scan、output。
    # 2. 逻辑：验证输入和业务约束，并遵守 CaseFactsAgent 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @staticmethod
    def _validate_coverage(*, scan: FactScanManifest, output: CaseFactsAgentOutput) -> None:
        coverage = output.coverage
        if (
            coverage.scan_id != scan.scan_id
            or coverage.mode != scan.mode
            or coverage.source_manifest_hash != scan.source_manifest_hash
        ):
            raise ValueError("Facts coverage does not belong to the trusted scan manifest")
        expected = set(scan.source_version_ids)
        scanned = set(coverage.scanned_source_version_ids)
        missing = set(coverage.missing_source_version_ids)
        if scanned.intersection(missing) or scanned.union(missing) != expected:
            raise ValueError("Facts coverage must account for every source version exactly once")
        if output.status is AgentResultStatus.COMPLETED and missing:
            raise ValueError("completed Facts output cannot leave source versions uncovered")
