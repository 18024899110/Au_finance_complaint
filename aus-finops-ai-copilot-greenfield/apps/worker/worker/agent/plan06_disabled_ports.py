"""Fail-closed domain ports until Plan 06 supplies real Draft and Compliance services."""

from __future__ import annotations

from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from packages.schemas.agent_output_types import ComplianceAgentProposal, DraftAgentProposal
from packages.schemas.agent_types import AgentDomainResultRef, AgentResultStatus, TrustedRunContext


class DraftDomainPort(Protocol):
    # 1. 输入：调用方传入的 self、context、proposal、operation_id。
    # 2. 逻辑：创建新的领域记录或任务，并遵守 DraftDomainPort 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentDomainResultRef；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def create_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef: ...


class ComplianceDomainPort(Protocol):
    # 1. 输入：调用方传入的 self、context、proposal、operation_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 ComplianceDomainPort 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentDomainResultRef；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def evaluate_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: ComplianceAgentProposal,
        operation_id: UUID,
    ) -> AgentDomainResultRef: ...


class Plan06DomainInactiveResult(BaseModel):
    """A stable result with no invented domain record reference."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal[AgentResultStatus.CAPABILITY_NOT_ACTIVE] = AgentResultStatus.CAPABILITY_NOT_ACTIVE
    reason_code: Literal["draft_domain_inactive", "compliance_domain_inactive"]
    result_ref: None = None


class Plan06DraftDomainNotActive:
    """Production default: does not create a placeholder Draft or Citation."""

    # 1. 输入：调用方传入的 self、context、proposal、operation_id。
    # 2. 逻辑：创建新的领域记录或任务，并遵守 Plan06DraftDomainNotActive 所属的业务约束。
    # 3. 输出：返回签名约定的 Plan06DomainInactiveResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def create_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> Plan06DomainInactiveResult:
        del context, proposal, operation_id
        return Plan06DomainInactiveResult(reason_code="draft_domain_inactive")


class Plan06ComplianceDomainNotActive:
    """Production default: does not create a placeholder Finding or approval."""

    # 1. 输入：调用方传入的 self、context、proposal、operation_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 Plan06ComplianceDomainNotActive 所属的业务约束。
    # 3. 输出：返回签名约定的 Plan06DomainInactiveResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def evaluate_candidate(
        self,
        *,
        context: TrustedRunContext,
        proposal: ComplianceAgentProposal,
        operation_id: UUID,
    ) -> Plan06DomainInactiveResult:
        del context, proposal, operation_id
        return Plan06DomainInactiveResult(reason_code="compliance_domain_inactive")
