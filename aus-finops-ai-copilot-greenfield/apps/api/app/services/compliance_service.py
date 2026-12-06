"""Persist immutable Compliance results after deterministic validation."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.compliance.severity import apply_severity_floor
from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.domain.drafts.state_machines import transition_draft
from apps.api.app.models.compliance import (
    ComplianceEvaluation,
    ComplianceFinding,
    ComplianceFindingEvidence,
)
from apps.api.app.models.draft import DraftVersion, DraftVersionEvent, DraftVersionState
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.repositories.compliance_repository import ComplianceRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ActorType, AuthorizedActor, ResourceType
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.draft_basis_service import DraftBasisService
from apps.api.app.services.run_operation_service import DomainResultRef, RunOperationService
from packages.schemas.agent_output_types import ComplianceAgentProposal, SemanticFindingProposal
from packages.schemas.agent_types import AgentName, AgentNodeId, TrustedRunContext
from packages.schemas.compliance import (
    ComplianceEvaluationRef,
    ComplianceStatus,
    DeterministicComplianceResult,
    EffectiveComplianceResult,
    FindingSeverity,
)
from packages.schemas.drafts import DraftLifecycleStatus


class ComplianceScopeError(LookupError):
    """Compliance input is outside the trusted Draft/Run scope."""


class ComplianceValidationError(ValueError):
    """An untrusted semantic proposal violates the persisted Compliance contract."""


class ComplianceConflictError(RuntimeError):
    """The Draft state changed while the evaluation was being persisted."""


@dataclass(frozen=True, slots=True)
class _PersistedFinding:
    finding: ComplianceFinding
    evidence: tuple[ComplianceFindingEvidence, ...]


class ComplianceService:
    """Own the atomic Evaluation/Finding and Draft-projection update boundary."""

    # 1. 输入：调用方传入的 self、session、rulesets。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession, *, rulesets: Mapping[str, ComplianceRuleSet]) -> None:
        self._session = session
        self._rulesets = dict(rulesets)
        self._repository = ComplianceRepository(session)
        self._operations = RunOperationService(session)
        self._basis = DraftBasisService(session)
        self._authorization = AuthorizationService(SecurityRepository(session))
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、trusted_context、proposal、deterministic_result、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceEvaluationRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def evaluate_candidate(
        self,
        *,
        trusted_context: TrustedRunContext,
        proposal: ComplianceAgentProposal,
        deterministic_result: DeterministicComplianceResult,
        operation_id: UUID,
    ) -> ComplianceEvaluationRef:
        self._validate_request(
            context=trusted_context,
            proposal=proposal,
            deterministic_result=deterministic_result,
            operation_id=operation_id,
        )
        created: ComplianceEvaluationRef | None = None

        # 1. 输入：调用方传入的 无显式参数。
        # 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
        # 3. 输出：返回签名约定的 DomainResultRef；异常场景按调用约定显式失败。
        # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
        async def operation() -> DomainResultRef:
            nonlocal created
            created = await self._persist_in_transaction(
                context=trusted_context,
                proposal=proposal,
                deterministic_result=deterministic_result,
                operation_id=operation_id,
            )
            return DomainResultRef(
                result_type="compliance_evaluation",
                result_id=created.evaluation_id,
                result_version=created.state_version,
            )

        replay = await self._operations.execute_once(
            tenant_id=trusted_context.tenant_id,
            run_id=trusted_context.run_id,
            node_id=AgentNodeId.COMPLIANCE.value,
            operation_key=f"compliance_evaluate:{proposal.draft_version_id}:{operation_id}",
            operation=operation,
        )
        if created is not None:
            return created
        evaluation = await self._repository.evaluation(
            tenant_id=trusted_context.tenant_id, evaluation_id=replay.result_id
        )
        if evaluation is None or evaluation.draft_version_id != proposal.draft_version_id:
            raise ComplianceScopeError("replayed Compliance evaluation is outside the trusted Draft")
        return ComplianceEvaluationRef(
            evaluation_id=evaluation.evaluation_id,
            draft_version_id=evaluation.draft_version_id,
            evaluation_hash=evaluation.evaluation_hash,
            status=ComplianceStatus(evaluation.status),
            state_version=replay.result_version,
        )

    # 1. 输入：调用方传入的 self、actor、draft_version_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 ComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 EffectiveComplianceResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_effective_result(
        self, *, actor: AuthorizedActor, draft_version_id: UUID
    ) -> EffectiveComplianceResult:
        evaluation = await self._repository.latest_evaluation(
            tenant_id=actor.tenant_id, draft_version_id=draft_version_id
        )
        if evaluation is None:
            raise ComplianceScopeError("Compliance evaluation is unavailable in this tenant")
        draft = await self._repository.draft_for_tenant(
            tenant_id=actor.tenant_id, draft_version_id=draft_version_id
        )
        if draft is None:
            raise ComplianceScopeError("Compliance Draft is unavailable in this tenant")
        await self._authorization.require(
            actor, Permission.COMPLIANCE_FINDING_READ, ResourceRef(ResourceType.CASE, draft.case_id)
        )
        state = await self._repository.lock_state(
            tenant_id=actor.tenant_id, draft_version_id=draft_version_id
        )
        if state is None:
            raise ComplianceScopeError("Compliance Draft state is unavailable")
        findings = await self._repository.findings(
            tenant_id=actor.tenant_id, evaluation_id=evaluation.evaluation_id
        )
        dispositions = await self._repository.dispositions(
            tenant_id=actor.tenant_id,
            finding_ids=frozenset(item.finding_id for item in findings),
        )
        accepted = {
            item.finding_id
            for item in dispositions
            if item.decision == "accepted_reviewable_risk"
        }
        blocking = tuple(
            item.finding_id
            for item in findings
            if item.is_blocking and (not item.is_reviewable or item.finding_id not in accepted)
        )
        warnings = tuple(item.finding_id for item in findings if not item.is_blocking)
        return EffectiveComplianceResult(
            evaluation=ComplianceEvaluationRef(
                evaluation_id=evaluation.evaluation_id,
                draft_version_id=draft_version_id,
                evaluation_hash=evaluation.evaluation_hash,
                status=ComplianceStatus(evaluation.status),
                state_version=state.state_version,
            ),
            effective_blocking_finding_ids=blocking,
            warning_finding_ids=warnings,
            accepted_reviewable_finding_ids=tuple(sorted(accepted, key=str)),
        )

    # 1. 输入：调用方传入的 self、context、proposal、deterministic_result、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceEvaluationRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _persist_in_transaction(
        self,
        *,
        context: TrustedRunContext,
        proposal: ComplianceAgentProposal,
        deterministic_result: DeterministicComplianceResult,
        operation_id: UUID,
    ) -> ComplianceEvaluationRef:
        draft = await self._trusted_draft(context=context, draft_version_id=proposal.draft_version_id)
        state = await self._repository.lock_state(
            tenant_id=context.tenant_id, draft_version_id=draft.draft_version_id
        )
        if state is None:
            raise ComplianceScopeError("Draft state is unavailable in the trusted scope")
        state_version = await self._begin_validation_if_needed(
            state=state,
            draft=draft,
            context=context,
            operation_id=operation_id,
        )
        ruleset = self._rulesets.get(deterministic_result.ruleset_version)
        if ruleset is None:
            raise ComplianceValidationError("deterministic Compliance ruleset is not registered")
        basis = await self._basis.assert_fresh(
            snapshot_id=draft.basis_snapshot_id,
            tenant_id=context.tenant_id,
            case_id=context.case_id,
        )
        if not basis.fresh:
            raise ComplianceValidationError("deterministic Compliance result is stale")
        semantic = await self._semantic_findings(
            draft=draft, proposal=proposal, ruleset=ruleset
        )
        deterministic = self._deterministic_findings(
            draft=draft, deterministic_result=deterministic_result, ruleset=ruleset
        )
        merged = _merge_findings(deterministic=deterministic, semantic=semantic)
        status = _status_for_findings(tuple(item.finding for item in merged))
        evaluation_id = uuid4()
        evaluation = ComplianceEvaluation(
            evaluation_id=evaluation_id,
            tenant_id=context.tenant_id,
            draft_version_id=draft.draft_version_id,
            draft_content_hash=draft.content_hash,
            basis_snapshot_id=draft.basis_snapshot_id,
            basis_snapshot_hash=draft.basis_snapshot_hash,
            run_id=context.run_id,
            attempt_no=await self._repository.next_attempt_no(
                tenant_id=context.tenant_id, draft_version_id=draft.draft_version_id
            ),
            ruleset_version=ruleset.ruleset_version,
            model_policy_ref=str(context.runtime_configuration.model_policy_id),
            prompt_bundle_ref=str(context.runtime_configuration.prompt_bundle_id),
            deterministic_result_hash=deterministic_result.result_hash,
            semantic_result_hash=_semantic_hash(proposal.semantic_finding_proposals),
            status=status.value,
            evaluation_hash=_evaluation_hash(
                draft=draft,
                ruleset=ruleset,
                deterministic_result=deterministic_result,
                findings=tuple(item.finding for item in merged),
            ),
        )
        findings = tuple(item.finding for item in merged)
        for item in findings:
            item.evaluation_id = evaluation_id
        links = tuple(link for item in merged for link in item.evidence)
        for link in links:
            link.finding_id = next(
                item.finding.finding_id for item in merged if link.finding_id == item.finding.finding_id
            )
        target = _draft_status_for_compliance(status)
        transition_draft(
            current=DraftLifecycleStatus.VALIDATING,
            target=target,
            reason_code=f"compliance_{status.value}",
        )
        event = DraftVersionEvent(
            event_id=uuid4(),
            tenant_id=context.tenant_id,
            draft_version_id=draft.draft_version_id,
            from_status=DraftLifecycleStatus.VALIDATING.value,
            to_status=target.value,
            reason_code=f"compliance_{status.value}",
            actor_type=ActorType.AGENT.value,
            actor_id=None,
            operation_id=operation_id,
            safe_metadata={
                "evaluation_id": str(evaluation_id),
                "finding_count": len(findings),
                "status": status.value,
            },
        )
        self._repository.add_evaluation(
            evaluation=evaluation, findings=findings, evidence_links=links, event=event
        )
        if not await self._repository.update_state_cas(
            tenant_id=context.tenant_id,
            draft_version_id=draft.draft_version_id,
            expected_version=state_version,
            lifecycle_status=target.value,
            evaluation_id=evaluation_id,
        ):
            raise ComplianceConflictError("Draft state CAS failed")
        await self._audit.record(
            AuditEvent(
                tenant_id=context.tenant_id,
                actor=_compliance_actor(context),
                action="compliance.evaluation_created",
                object_type="compliance_evaluation",
                object_id=str(evaluation_id),
                data_classification="case_metadata",
                before_summary=None,
                after_summary={"finding_count": len(findings), "status": status.value},
                metadata={
                    "draft_version_id": str(draft.draft_version_id),
                    "operation_id": str(operation_id),
                    "triggering_actor_id": str(context.triggering_actor_id),
                },
            )
        )
        await self._session.flush()
        return ComplianceEvaluationRef(
            evaluation_id=evaluation_id,
            draft_version_id=draft.draft_version_id,
            evaluation_hash=evaluation.evaluation_hash,
            status=status,
            state_version=state_version + 1,
        )

    # 1. 输入：调用方传入的 self、state、draft、context、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _begin_validation_if_needed(
        self, *, state: DraftVersionState, draft: DraftVersion, context: TrustedRunContext, operation_id: UUID
    ) -> int:
        current = DraftLifecycleStatus(state.lifecycle_status)
        if current is DraftLifecycleStatus.VALIDATING:
            return state.state_version
        if current is not DraftLifecycleStatus.GENERATED:
            raise ComplianceConflictError("Draft is not available for a new Compliance evaluation")
        transition_draft(
            current=DraftLifecycleStatus.GENERATED,
            target=DraftLifecycleStatus.VALIDATING,
            reason_code="compliance_validation_started",
        )
        expected_version = state.state_version
        if not await self._repository.update_state_cas(
            tenant_id=context.tenant_id,
            draft_version_id=draft.draft_version_id,
            expected_version=expected_version,
            lifecycle_status=DraftLifecycleStatus.VALIDATING.value,
            evaluation_id=state.latest_compliance_evaluation_id,
        ):
            raise ComplianceConflictError("Draft validation start CAS failed")
        self._session.add(
            DraftVersionEvent(
                event_id=uuid4(), tenant_id=context.tenant_id, draft_version_id=draft.draft_version_id,
                from_status=DraftLifecycleStatus.GENERATED.value,
                to_status=DraftLifecycleStatus.VALIDATING.value,
                reason_code="compliance_validation_started", actor_type=ActorType.AGENT.value,
                actor_id=None, operation_id=operation_id, safe_metadata={},
            )
        )
        return expected_version + 1

    # 1. 输入：调用方传入的 self、context、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _trusted_draft(self, *, context: TrustedRunContext, draft_version_id: UUID) -> DraftVersion:
        draft = await self._repository.lock_draft(
            tenant_id=context.tenant_id, case_id=context.case_id, conversation_id=context.conversation_id,
            turn_id=context.turn_id, run_id=context.run_id, draft_version_id=draft_version_id,
        )
        if draft is None:
            raise ComplianceScopeError("Draft is outside the trusted Compliance scope")
        return draft

    # 1. 输入：调用方传入的 self、draft、proposal、ruleset。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[_PersistedFinding, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _semantic_findings(self, *, draft: DraftVersion, proposal: ComplianceAgentProposal, ruleset: ComplianceRuleSet) -> tuple[_PersistedFinding, ...]:
        sections = {item.section_key: item for item in await self._repository.sections(tenant_id=draft.tenant_id, draft_version_id=draft.draft_version_id)}
        evidence_ids = frozenset(item_id for proposal_item in proposal.semantic_finding_proposals for item_id in proposal_item.evidence_ids)
        evidence = {item.evidence_id: item for item in await self._repository.active_evidence(tenant_id=draft.tenant_id, case_id=draft.case_id, evidence_ids=evidence_ids)}
        if set(evidence) != evidence_ids:
            raise ComplianceValidationError("semantic finding Evidence is outside the active Draft Case")
        results: list[_PersistedFinding] = []
        seen: set[str] = set()
        for proposal_item in proposal.semantic_finding_proposals:
            section = sections.get(proposal_item.draft_section_id)
            if section is None:
                raise ComplianceValidationError("semantic finding section is not in the Draft")
            policy = apply_severity_floor(finding_type=proposal_item.finding_type, proposed=FindingSeverity(proposal_item.proposed_severity), ruleset=ruleset)
            fingerprint = _semantic_fingerprint(proposal_item, section.section_id, evidence)
            if fingerprint in seen:
                raise ComplianceValidationError("duplicate semantic finding")
            seen.add(fingerprint)
            finding = ComplianceFinding(
                finding_id=uuid4(), tenant_id=draft.tenant_id, evaluation_id=uuid4(), draft_version_id=draft.draft_version_id,
                section_id=section.section_id, finding_type=proposal_item.finding_type,
                severity_floor=policy.severity.value, final_severity=policy.severity.value,
                is_blocking=policy.blocking, is_reviewable=policy.reviewable, is_hard_block=policy.hard_block,
                statement=proposal_item.statement, reason=proposal_item.reason_code,
                required_action=proposal_item.required_action, evidence_refs_hash=_evidence_hash(proposal_item.evidence_ids, evidence),
                origin="semantic", fingerprint=fingerprint,
            )
            links = tuple(ComplianceFindingEvidence(
                tenant_id=draft.tenant_id, case_id=draft.case_id, finding_id=finding.finding_id,
                evidence_id=item_id, evidence_version=evidence[item_id].version, evidence_content_hash=evidence[item_id].content_hash,
            ) for item_id in sorted(proposal_item.evidence_ids, key=str))
            results.append(_PersistedFinding(finding=finding, evidence=links))
        return tuple(results)

    # 1. 输入：调用方传入的 self、draft、deterministic_result、ruleset。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[_PersistedFinding, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _deterministic_findings(
        self,
        *,
        draft: DraftVersion,
        deterministic_result: DeterministicComplianceResult,
        ruleset: ComplianceRuleSet,
    ) -> tuple[_PersistedFinding, ...]:
        if tuple(item.finding_ref for item in deterministic_result.findings) != deterministic_result.finding_refs:
            raise ComplianceValidationError("deterministic finding references do not match their details")
        if deterministic_result.hard_blocked != any(item.hard_block for item in deterministic_result.findings):
            raise ComplianceValidationError("deterministic hard-block status does not match its findings")
        for item in deterministic_result.findings:
            policy = apply_severity_floor(
                finding_type=item.finding_type, proposed=item.severity, ruleset=ruleset
            )
            if (
                item.severity != policy.severity
                or item.blocking != policy.blocking
                or item.reviewable != policy.reviewable
                or item.hard_block != policy.hard_block
            ):
                raise ComplianceValidationError("deterministic finding policy is stale or lowered")
        return tuple(_PersistedFinding(
            finding=ComplianceFinding(
                finding_id=item.finding_ref.object_id, tenant_id=draft.tenant_id, evaluation_id=uuid4(), draft_version_id=draft.draft_version_id,
                section_id=None, finding_type=item.finding_type, severity_floor=item.severity.value,
                final_severity=item.severity.value, is_blocking=item.blocking, is_reviewable=item.reviewable,
                is_hard_block=item.hard_block, statement="Deterministic compliance finding.",
                reason=item.finding_type, required_action="Resolve the deterministic compliance finding.",
                evidence_refs_hash=item.finding_ref.content_hash or "0" * 64, origin="deterministic", fingerprint=item.finding_ref.content_hash or "0" * 64,
            ), evidence=()
        ) for item in deterministic_result.findings)

    # 1. 输入：调用方传入的 context、proposal、deterministic_result、operation_id。
    # 2. 逻辑：验证输入和业务约束，并遵守 ComplianceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_request(*, context: TrustedRunContext, proposal: ComplianceAgentProposal, deterministic_result: DeterministicComplianceResult, operation_id: UUID) -> None:
        if context.agent is not AgentName.COMPLIANCE or context.node_id is not AgentNodeId.COMPLIANCE:
            raise ComplianceScopeError("only Compliance may persist Compliance findings")
        if context.operation_id != operation_id:
            raise ComplianceScopeError("Compliance operation ID does not match the trusted Run")
        if proposal.draft_version_id != deterministic_result.draft_version_id:
            raise ComplianceValidationError("semantic and deterministic results target different Drafts")

# 1. 输入：调用方传入的 deterministic、semantic。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[_PersistedFinding, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _merge_findings(
    *, deterministic: tuple[_PersistedFinding, ...], semantic: tuple[_PersistedFinding, ...]
) -> tuple[_PersistedFinding, ...]:
    """Keep independent semantic risk findings even when their types overlap."""

    merged = list(deterministic)
    fingerprints = {item.finding.fingerprint for item in deterministic}
    for item in semantic:
        if item.finding.fingerprint not in fingerprints:
            merged.append(item)
            fingerprints.add(item.finding.fingerprint)
    return tuple(merged)


# 1. 输入：调用方传入的 findings。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ComplianceStatus；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _status_for_findings(findings: tuple[ComplianceFinding, ...]) -> ComplianceStatus:
    if any(item.is_hard_block or (item.is_blocking and not item.is_reviewable) for item in findings):
        return ComplianceStatus.BLOCKED
    if any(item.is_blocking for item in findings):
        return ComplianceStatus.REQUIRES_HUMAN_REVIEW
    return ComplianceStatus.PASSED


# 1. 输入：调用方传入的 status。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftLifecycleStatus；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _draft_status_for_compliance(status: ComplianceStatus) -> DraftLifecycleStatus:
    return {
        ComplianceStatus.PASSED: DraftLifecycleStatus.PASSED,
        ComplianceStatus.REQUIRES_HUMAN_REVIEW: DraftLifecycleStatus.REQUIRES_HUMAN_REVIEW,
        ComplianceStatus.BLOCKED: DraftLifecycleStatus.BLOCKED,
    }[status]


# 1. 输入：调用方传入的 proposals。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _semantic_hash(proposals: tuple[SemanticFindingProposal, ...]) -> str:
    return _hash(
        [
            item.model_dump(
                mode="json", exclude={"statement", "required_action", "suggested_wording"}
            )
            for item in proposals
        ]
    )


# 1. 输入：调用方传入的 proposal、section_id、evidence。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _semantic_fingerprint(proposal: SemanticFindingProposal, section_id: UUID, evidence: Mapping[UUID, EvidenceItem]) -> str:
    return _hash({"type": proposal.finding_type, "section_id": str(section_id), "reason_code": proposal.reason_code, "evidence": [_evidence_identity(evidence[item_id]) for item_id in sorted(proposal.evidence_ids, key=str)]})


# 1. 输入：调用方传入的 evidence_ids、evidence。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _evidence_hash(evidence_ids: tuple[UUID, ...], evidence: Mapping[UUID, EvidenceItem]) -> str:
    return _hash([_evidence_identity(evidence[item_id]) for item_id in sorted(evidence_ids, key=str)])


# 1. 输入：调用方传入的 item。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _evidence_identity(item: EvidenceItem) -> dict[str, object]:
    return {"evidence_id": str(item.evidence_id), "version": item.version, "content_hash": item.content_hash}


# 1. 输入：调用方传入的 draft、ruleset、deterministic_result、findings。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _evaluation_hash(*, draft: DraftVersion, ruleset: ComplianceRuleSet, deterministic_result: DeterministicComplianceResult, findings: tuple[ComplianceFinding, ...]) -> str:
    return _hash({"draft_version_id": str(draft.draft_version_id), "content_hash": draft.content_hash, "basis_hash": draft.basis_snapshot_hash, "ruleset_hash": ruleset.ruleset_hash, "deterministic_result_hash": deterministic_result.result_hash, "findings": sorted(item.fingerprint for item in findings)})


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# 1. 输入：调用方传入的 context。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AuthorizedActor；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _compliance_actor(context: TrustedRunContext) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid5(NAMESPACE_URL, f"agent:compliance:{context.tenant_id}"),
        actor_type=ActorType.AGENT,
        user_id=None,
        tenant_id=context.tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id=str(context.operation_id),
    )
