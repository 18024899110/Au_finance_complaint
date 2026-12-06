"""Worker ports that invoke the Plan 06 API domain-service boundary.

The adapters accept only a trusted Run projection and typed Agent proposals.  They have no
repository access and deliberately are not installed in the Worker composition root yet; capability
activation remains the separate deterministic gate.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.api.app.services.compliance_service import ComplianceService
from apps.api.app.services.deterministic_compliance_service import DeterministicComplianceService
from apps.api.app.services.draft_citation_service import (
    CitationClaimClassifier,
    DraftCitationService,
)
from apps.api.app.services.draft_service import (
    DraftService,
    PolicyApplicabilitySignatureProvider,
    UnavailablePolicyApplicabilitySignatureProvider,
)
from apps.worker.worker.agent.plan06_disabled_ports import ComplianceDomainPort, DraftDomainPort
from packages.agent_harness.capability_gate import (
    AgentCapabilityUnavailable,
    CapabilitySnapshot,
    require_interactive_capabilities,
    require_plan06_activation_evidence,
)
from packages.schemas.agent_output_types import (
    ComplianceAgentProposal,
    DraftAgentProposal,
)
from packages.schemas.agent_types import AgentDomainResultRef, TrustedRunContext


class Plan06DomainServiceBoundary(Protocol):
    """The Worker-facing API application boundary for immutable Plan 06 changes."""

    # 1. 输入：调用方传入的 self、context、proposal、operation_id。
    # 2. 逻辑：创建新的领域记录或任务，并遵守 Plan06DomainServiceBoundary 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentDomainResultRef；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def create_draft_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef: ...

    # 1. 输入：调用方传入的 self、context、proposal、operation_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Plan06DomainServiceBoundary 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentDomainResultRef；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def evaluate_compliance_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: ComplianceAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef: ...


class Plan06DraftDomainAdapter(DraftDomainPort):
    """Delegate Draft creation to the API domain-service boundary."""

    # 1. 输入：调用方传入的 self、boundary。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Plan06DraftDomainAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, boundary: Plan06DomainServiceBoundary) -> None:
        self._boundary = boundary

    # 1. 输入：调用方传入的 self、context、proposal、operation_id。
    # 2. 逻辑：创建新的领域记录或任务，并遵守 Plan06DraftDomainAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentDomainResultRef；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def create_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef:
        return await self._boundary.create_draft_candidate(
            context=context,
            proposal=proposal,
            operation_id=operation_id,
        )


class Plan06ComplianceDomainAdapter(ComplianceDomainPort):
    """Delegate deterministic and semantic Compliance to the API service boundary."""

    # 1. 输入：调用方传入的 self、boundary。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Plan06ComplianceDomainAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, boundary: Plan06DomainServiceBoundary) -> None:
        self._boundary = boundary

    # 1. 输入：调用方传入的 self、context、proposal、operation_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Plan06ComplianceDomainAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentDomainResultRef；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def evaluate_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: ComplianceAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef:
        return await self._boundary.evaluate_compliance_candidate(
            context=context,
            proposal=proposal,
            operation_id=operation_id,
        )


@dataclass(frozen=True, slots=True)
class Plan06DomainConfiguration:
    """Approved immutable configuration supplied by the Worker composition root."""

    rulesets: Mapping[str, ComplianceRuleSet]
    citation_classifiers: Mapping[str, CitationClaimClassifier] | None = None
    policy_signature_provider: PolicyApplicabilitySignatureProvider | None = None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Plan06DomainConfiguration 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        rulesets = dict(self.rulesets)
        if not rulesets:
            raise ValueError("at least one approved Compliance ruleset is required")
        if any(key != ruleset.ruleset_version for key, ruleset in rulesets.items()):
            raise ValueError("Compliance ruleset map keys must match ruleset versions")
        object.__setattr__(self, "rulesets", rulesets)
        object.__setattr__(self, "citation_classifiers", dict(self.citation_classifiers or {}))


class Plan06RuntimeNotActive(RuntimeError):
    """The Worker must not install Plan 06 ports outside an approved activation snapshot."""


@dataclass(frozen=True, slots=True)
class Plan06DomainPorts:
    draft: Plan06DraftDomainAdapter
    compliance: Plan06ComplianceDomainAdapter


# 1. 输入：调用方传入的 snapshot、configuration、session_factory。
# 2. 逻辑：组装任务、投影或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Plan06DomainPorts；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def build_plan06_domain_ports(
    *,
    snapshot: CapabilitySnapshot,
    configuration: Plan06DomainConfiguration,
    session_factory: async_sessionmaker[AsyncSession],
) -> Plan06DomainPorts:
    """Build real mutable ports only after deterministic capability and evidence checks."""
    try:
        require_interactive_capabilities(snapshot)
        require_plan06_activation_evidence(snapshot)
    except AgentCapabilityUnavailable as error:
        raise Plan06RuntimeNotActive("Plan 06 activation evidence is not current") from error
    boundary = LocalPlan06DomainServiceBoundary(
        session_factory=session_factory,
        configuration=configuration,
    )
    return Plan06DomainPorts(
        draft=Plan06DraftDomainAdapter(boundary),
        compliance=Plan06ComplianceDomainAdapter(boundary),
    )


class LocalPlan06DomainServiceBoundary:
    """In-process local boundary that composes API services with short-lived sessions.

    It intentionally uses the services' public methods.  Their individual durable Run-operation
    records make a crash between Draft and Citation, or before graph checkpointing, replay-safe.
    """

    # 1. 输入：调用方传入的 self、session_factory、configuration。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 LocalPlan06DomainServiceBoundary 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        configuration: Plan06DomainConfiguration,
    ) -> None:
        self._sessions = session_factory
        self._configuration = configuration
        self._policy_signature_provider = (
            configuration.policy_signature_provider or UnavailablePolicyApplicabilitySignatureProvider()
        )

    # 1. 输入：调用方传入的 self、context、proposal、operation_id。
    # 2. 逻辑：创建新的领域记录或任务，并遵守 LocalPlan06DomainServiceBoundary 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentDomainResultRef；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def create_draft_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef:
        async with self._sessions() as session:
            draft = await DraftService(
                session, policy_signature_provider=self._policy_signature_provider
            ).create_from_agent(
                trusted_context=context,
                proposal=proposal,
                operation_id=operation_id,
            )
        async with self._sessions() as session:
            await DraftCitationService(
                session, classifiers=self._configuration.citation_classifiers
            ).materialize_for_agent_draft(
                trusted_context=context,
                draft_version_id=draft.draft_version_id,
                proposal=proposal,
                operation_id=operation_id,
            )
        return AgentDomainResultRef(
            result_type="draft_version",
            result_id=draft.draft_version_id,
            result_version=draft.version_no,
            content_hash=draft.content_hash,
        )

    # 1. 输入：调用方传入的 self、context、proposal、operation_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 LocalPlan06DomainServiceBoundary 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentDomainResultRef；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def evaluate_compliance_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: ComplianceAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef:
        ruleset = self._ruleset_for(context)
        async with self._sessions() as session:
            deterministic = await DeterministicComplianceService(
                session, rulesets=self._configuration.rulesets
            ).evaluate(
                trusted_context=context,
                draft_version_id=proposal.draft_version_id,
                ruleset_version=ruleset.ruleset_version,
                operation_id=operation_id,
            )
        async with self._sessions() as session:
            evaluation = await ComplianceService(
                session, rulesets=self._configuration.rulesets
            ).evaluate_candidate(
                trusted_context=context,
                proposal=proposal,
                deterministic_result=deterministic,
                operation_id=operation_id,
            )
        return AgentDomainResultRef(
            result_type="compliance_evaluation",
            result_id=evaluation.evaluation_id,
            result_version=evaluation.state_version,
            content_hash=evaluation.evaluation_hash,
        )

    # 1. 输入：调用方传入的 self、context。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 LocalPlan06DomainServiceBoundary 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceRuleSet；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def _ruleset_for(self, context: TrustedRunContext) -> ComplianceRuleSet:
        """Use the approved configuration reference, never a model-selected ruleset version."""
        del context
        if len(self._configuration.rulesets) != 1:
            raise ValueError("the runtime must bind exactly one approved Compliance ruleset")
        return next(iter(self._configuration.rulesets.values()))
