"""Transactional orchestration for the Case Facts Agent boundary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.case_fact_scan_service import CaseFactScanService
from apps.api.app.services.evidence_service import (
    EvidenceApplicationResult,
    EvidenceService,
    TrustedEvidenceRunScope,
)
from packages.schemas.agent_output_types import CaseFactsAgentOutput, FactScanManifest
from packages.schemas.agent_types import AgentResultStatus, TrustedRunContext
from packages.schemas.context_types import EphemeralAgentContext


class CaseFactsNode(Protocol):
    # 1. 输入：调用方传入的 self、context、ephemeral_context、scan。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseFactsNode 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseFactsAgentOutput；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def run(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        scan: FactScanManifest,
    ) -> CaseFactsAgentOutput: ...


@dataclass(frozen=True, slots=True)
class CaseFactsExecutionResult:
    scan: FactScanManifest
    status: AgentResultStatus
    evidence_ids: tuple[UUID, ...]
    gap_codes: tuple[str, ...]


class CaseFactsExecutionService:
    """Keep scan state and Evidence writes in the caller's transaction.

    The Agent emits an untrusted proposal. Only ``EvidenceService`` can materialize it, and a
    scan is marked complete after coverage and proposal application have both succeeded.
    """

    # 1. 输入：调用方传入的 self、scan_service、evidence_service、agent_actor、node。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseFactsExecutionService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        *,
        scan_service: CaseFactScanService,
        evidence_service: EvidenceService,
        agent_actor: AuthorizedActor,
        node: CaseFactsNode | None = None,
    ) -> None:
        self._scans = scan_service
        self._evidence = evidence_service
        self._agent_actor = agent_actor
        self._node = node

    # 1. 输入：调用方传入的 self、context、ephemeral_context、mode、expected_case_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseFactsExecutionService 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseFactsExecutionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def execute(
        self,
        *,
        context: TrustedRunContext,
        ephemeral_context: EphemeralAgentContext,
        mode: Literal["full", "incremental", "targeted"],
        expected_case_version: int,
    ) -> CaseFactsExecutionResult:
        if self._node is None:
            raise RuntimeError("Case Facts node is not configured")
        scan = await self._scans.open_scan(
            context=context, mode=mode, expected_case_version=expected_case_version
        )
        try:
            output = await self._node.run(
                context=context, ephemeral_context=ephemeral_context, scan=scan
            )
            evidence = await self._apply_proposal(context=context, output=output)
            completed = await self._scans.complete_scan(
                context=context,
                scan_id=scan.scan_id,
                expected_version=scan.version,
                coverage=output.coverage,
            )
            return CaseFactsExecutionResult(
                scan=completed,
                status=output.status,
                evidence_ids=evidence.evidence_ids,
                gap_codes=output.coverage.gap_codes,
            )
        except Exception:
            # The open scan remains recoverable unless the caller rolls back the transaction.
            # Do not hide the original failure behind a best-effort cancellation write.
            raise

    # 1. 输入：调用方传入的 self、context、scan。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseFactsExecutionService 所属的业务约束。
    # 3. 输出：返回签名约定的 FactScanManifest；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def cancel(
        self, *, context: TrustedRunContext, scan: FactScanManifest
    ) -> FactScanManifest:
        return await self._scans.cancel_scan(
            context=context, scan_id=scan.scan_id, expected_version=scan.version
        )

    # 1. 输入：调用方传入的 self、context、output。
    # 2. 逻辑：应用既定领域规则，并遵守 CaseFactsExecutionService 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceApplicationResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _apply_proposal(
        self, *, context: TrustedRunContext, output: CaseFactsAgentOutput
    ) -> EvidenceApplicationResult:
        proposal = output.proposal
        if proposal is None:
            return EvidenceApplicationResult(evidence_ids=())
        if output.status is not AgentResultStatus.COMPLETED:
            raise ValueError("a non-completed Facts result cannot persist an Evidence proposal")
        return await self._evidence.apply_agent_proposal(
            actor=self._agent_actor,
            scope=TrustedEvidenceRunScope(
                tenant_id=context.tenant_id,
                case_id=context.case_id,
                run_id=context.run_id,
                node_id=context.node_id.value,
            ),
            changeset=proposal,
        )
