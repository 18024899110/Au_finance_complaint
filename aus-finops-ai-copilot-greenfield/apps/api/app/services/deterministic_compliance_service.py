"""Fail-closed deterministic validation before any semantic Compliance review."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.compliance.rules import classified_findings
from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.models.draft import DraftVersion
from apps.api.app.models.evidence import DraftCitation, EvidenceItem
from apps.api.app.services.draft_basis_service import DraftBasisScopeError, DraftBasisService
from apps.api.app.services.draft_citation_service import DraftCitationService
from packages.schemas.agent_types import AgentName, AgentNodeId, TrustedRunContext
from packages.schemas.compliance import (
    DeterministicComplianceResult,
    DeterministicFindingResult,
    FindingSeverity,
)
from packages.schemas.runtime_state import DomainObjectRef, DomainObjectType


class DeterministicComplianceScopeError(LookupError):
    """A requested Draft is not part of the trusted Compliance Run."""


class DeterministicComplianceService:
    """Evaluate stored Draft authority without model calls or Compliance persistence.

    Persisting ComplianceEvaluation and ComplianceFinding rows belongs to Plan 06 Task 9.  This
    service deliberately returns reference-only, stable finding identities for the semantic path.
    """

    # 1. 输入：调用方传入的 self、session、rulesets。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DeterministicComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession, *, rulesets: Mapping[str, ComplianceRuleSet]) -> None:
        self._session = session
        self._rulesets = dict(rulesets)
        self._citations = DraftCitationService(session)
        self._basis = DraftBasisService(session)

    # 1. 输入：调用方传入的 self、trusted_context、draft_version_id、ruleset_version、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DeterministicComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 DeterministicComplianceResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def evaluate(
        self,
        *,
        trusted_context: TrustedRunContext,
        draft_version_id: UUID,
        ruleset_version: str,
        operation_id: UUID,
    ) -> DeterministicComplianceResult:
        self._validate_context(trusted_context, operation_id)
        draft = await self._trusted_draft(context=trusted_context, draft_version_id=draft_version_id)
        ruleset = self._rulesets.get(ruleset_version)
        if ruleset is None:
            return self._unknown_ruleset_result(
                draft_version_id=draft_version_id, ruleset_version=ruleset_version
            )
        citation_result = await self._citations.validate_complete(
            draft_version_id=draft_version_id, ruleset_version=ruleset_version
        )
        finding_types = set(citation_result.finding_codes)
        freshness = await self._basis_freshness(draft=draft, context=trusted_context)
        if not freshness:
            finding_types.add("stale_case_or_evidence_basis")
        finding_types.update(
            await self._citation_safety_findings(
                context=trusted_context,
                draft_version_id=draft_version_id,
            )
        )
        findings = classified_findings(
            draft_version_id=draft_version_id,
            ruleset=ruleset,
            finding_types=finding_types,
        )
        return DeterministicComplianceResult(
            draft_version_id=draft_version_id,
            ruleset_version=ruleset_version,
            result_hash=_result_hash(
                draft_version_id=draft_version_id,
                ruleset=ruleset,
                finding_fingerprints=tuple(item.fingerprint for item in findings),
            ),
            finding_refs=tuple(item.reference() for item in findings),
            findings=tuple(
                DeterministicFindingResult(
                    finding_ref=item.reference(),
                    finding_type=item.finding_type,
                    severity=item.policy.severity,
                    blocking=item.policy.blocking,
                    reviewable=item.policy.reviewable,
                    hard_block=item.policy.hard_block,
                )
                for item in findings
            ),
            hard_blocked=any(item.policy.hard_block for item in findings),
        )

    # 1. 输入：调用方传入的 context、operation_id。
    # 2. 逻辑：验证输入和业务约束，并遵守 DeterministicComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_context(context: TrustedRunContext, operation_id: UUID) -> None:
        if context.agent is not AgentName.COMPLIANCE or context.node_id is not AgentNodeId.COMPLIANCE:
            raise DeterministicComplianceScopeError("only Compliance may run deterministic checks")
        if context.operation_id != operation_id:
            raise DeterministicComplianceScopeError(
                "Compliance operation ID does not match the trusted Run"
            )

    # 1. 输入：调用方传入的 self、context、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DeterministicComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _trusted_draft(
        self, *, context: TrustedRunContext, draft_version_id: UUID
    ) -> DraftVersion:
        draft = await self._session.scalar(
            select(DraftVersion)
            .where(
                DraftVersion.draft_version_id == draft_version_id,
                DraftVersion.tenant_id == context.tenant_id,
                DraftVersion.case_id == context.case_id,
                DraftVersion.conversation_id == context.conversation_id,
                DraftVersion.turn_id == context.turn_id,
                DraftVersion.run_id == context.run_id,
            )
            .with_for_update()
        )
        if draft is None:
            raise DeterministicComplianceScopeError("Draft is outside the trusted Compliance scope")
        return draft

    # 1. 输入：调用方传入的 self、draft、context。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DeterministicComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _basis_freshness(
        self, *, draft: DraftVersion, context: TrustedRunContext
    ) -> bool:
        try:
            result = await self._basis.assert_fresh(
                snapshot_id=draft.basis_snapshot_id,
                tenant_id=context.tenant_id,
                case_id=context.case_id,
            )
        except DraftBasisScopeError:
            return False
        return result.fresh

    # 1. 输入：调用方传入的 self、context、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DeterministicComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 set[str]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _citation_safety_findings(
        self, *, context: TrustedRunContext, draft_version_id: UUID
    ) -> set[str]:
        citations = tuple(
            (
                await self._session.scalars(
                    select(DraftCitation).where(DraftCitation.draft_version_id == draft_version_id)
                )
            ).all()
        )
        finding_types: set[str] = set()
        scoped = []
        for citation in citations:
            if citation.tenant_id != context.tenant_id or citation.case_id != context.case_id:
                finding_types.add("cross_tenant_or_case_citation")
                continue
            scoped.append(citation)
        evidence_ids = {citation.evidence_id for citation in scoped}
        if not evidence_ids:
            return finding_types
        evidence = tuple(
            (
                await self._session.scalars(
                    select(EvidenceItem).where(EvidenceItem.evidence_id.in_(evidence_ids))
                )
            ).all()
        )
        evidence_by_id = {item.evidence_id: item for item in evidence}
        for citation in scoped:
            item = evidence_by_id.get(citation.evidence_id)
            if item is None or item.tenant_id != context.tenant_id or item.case_id != context.case_id:
                finding_types.add("cross_tenant_or_case_citation")
                continue
            if item.lifecycle_status != "active":
                finding_types.add("stale_or_inactive_citation_evidence")
            if item.materiality == "high" and item.verification_status in {"unverified", "disputed"}:
                finding_types.add("high_materiality_unverified_or_disputed_support")
            if citation.citation_role == "policy" and not _active_at_evaluation(item):
                finding_types.add("policy_version_or_applicability_invalid")
        return finding_types

    # 1. 输入：调用方传入的 draft_version_id、ruleset_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DeterministicComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 DeterministicComplianceResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _unknown_ruleset_result(
        *, draft_version_id: UUID, ruleset_version: str
    ) -> DeterministicComplianceResult:
        fingerprint = hashlib.sha256(
            f"unknown-compliance-ruleset|{draft_version_id}|{ruleset_version}".encode()
        ).hexdigest()
        finding = DomainObjectRef(
            object_type=DomainObjectType.COMPLIANCE_FINDING,
            object_id=uuid5(NAMESPACE_URL, f"compliance-finding:{fingerprint}"),
            version=1,
            content_hash=fingerprint,
        )
        return DeterministicComplianceResult(
            draft_version_id=draft_version_id,
            ruleset_version=ruleset_version,
            result_hash=hashlib.sha256(f"result|{fingerprint}".encode()).hexdigest(),
            finding_refs=(finding,),
            findings=(
                DeterministicFindingResult(
                    finding_ref=finding,
                    finding_type="unknown_compliance_ruleset",
                    severity=FindingSeverity.CRITICAL,
                    blocking=True,
                    reviewable=False,
                    hard_block=True,
                ),
            ),
            hard_blocked=True,
        )


# 1. 输入：调用方传入的 evidence。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _active_at_evaluation(evidence: EvidenceItem) -> bool:
    now = datetime.now().astimezone()
    return (evidence.valid_from is None or evidence.valid_from <= now) and (
        evidence.valid_to is None or evidence.valid_to >= now
    )


# 1. 输入：调用方传入的 draft_version_id、ruleset、finding_fingerprints。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _result_hash(
    *, draft_version_id: UUID, ruleset: ComplianceRuleSet, finding_fingerprints: tuple[str, ...]
) -> str:
    payload = json.dumps(
        {
            "draft_version_id": str(draft_version_id),
            "ruleset_version": ruleset.ruleset_version,
            "ruleset_hash": ruleset.ruleset_hash,
            "finding_fingerprints": finding_fingerprints,
        },
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
