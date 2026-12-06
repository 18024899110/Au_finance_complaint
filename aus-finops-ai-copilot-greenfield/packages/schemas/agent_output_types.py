"""Ephemeral, strictly typed output proposals for each of the six Agents."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.agent_types import (
    AgentName,
    AgentNodeId,
    AgentResultStatus,
    PlanReasonCode,
    TurnIntent,
    validate_draft_compliance_repair_chain,
)
from packages.schemas.evidence_types import ProposedEvidenceChangeSet
from packages.schemas.retrieval_types import RetrievalGapCode


class SupervisorPlanProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: Literal[AgentName.SUPERVISOR] = AgentName.SUPERVISOR
    turn_intents: tuple[TurnIntent, ...] = Field(min_length=1)
    proposed_nodes: tuple[AgentNodeId, ...] = Field(min_length=1)
    reason_codes: tuple[PlanReasonCode, ...] = Field(min_length=1)
    requires_human_review: bool

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 SupervisorPlanProposal 所属的业务约束。
    # 3. 输出：返回签名约定的 'SupervisorPlanProposal'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def keeps_plan_nodes_paired_and_safe(self) -> "SupervisorPlanProposal":
        if len(self.proposed_nodes) != len(self.reason_codes):
            raise ValueError("every proposed node requires one reason code")
        non_agent_nodes = {AgentNodeId.AWAIT_HUMAN, AgentNodeId.FINALIZE}
        if any(node in non_agent_nodes for node in self.proposed_nodes):
            raise ValueError("Supervisor cannot propose non-Agent graph nodes")
        validate_draft_compliance_repair_chain(
            nodes=self.proposed_nodes,
            reason_codes=self.reason_codes,
            subject="proposal",
        )
        return self


class FactsCoverageResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    scan_id: UUID
    mode: Literal["full", "incremental", "targeted"]
    source_manifest_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    all_case_fields_scanned: bool
    scanned_source_version_ids: tuple[UUID, ...]
    missing_source_version_ids: tuple[UUID, ...]
    gap_codes: tuple[str, ...]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 FactsCoverageResult 所属的业务约束。
    # 3. 输出：返回签名约定的 'FactsCoverageResult'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def full_coverage_has_no_missing_sources(self) -> "FactsCoverageResult":
        if len(set(self.scanned_source_version_ids)) != len(self.scanned_source_version_ids):
            raise ValueError("scanned source versions must be unique")
        if len(set(self.missing_source_version_ids)) != len(self.missing_source_version_ids):
            raise ValueError("missing source versions must be unique")
        if self.mode == "full" and (
            not self.all_case_fields_scanned or self.missing_source_version_ids
        ):
            raise ValueError("a full scan requires all fields and no missing sources")
        return self


class FactScanManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    scan_id: UUID
    tenant_id: UUID
    case_id: UUID
    run_id: UUID
    mode: Literal["full", "incremental", "targeted"]
    case_version: int = Field(ge=1)
    source_version_ids: tuple[UUID, ...]
    source_manifest_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal["open", "processing", "completed", "failed", "cancelled"]
    version: int = Field(ge=1)


class CaseFactsAgentOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: Literal[AgentName.CASE_FACTS] = AgentName.CASE_FACTS
    proposal: ProposedEvidenceChangeSet | None
    coverage: FactsCoverageResult
    status: AgentResultStatus


class PolicyIssueResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    issue_id: UUID
    applicability_date: date | None
    retrieval_bundle_ids: tuple[UUID, ...] = Field(max_length=2)
    selected_policy_evidence_ids: tuple[UUID, ...]
    gap_codes: tuple[RetrievalGapCode, ...]
    requires_human_review: bool

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 PolicyIssueResult 所属的业务约束。
    # 3. 输出：返回签名约定的 'PolicyIssueResult'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def missing_date_requires_human_review(self) -> "PolicyIssueResult":
        if self.applicability_date is None and not self.requires_human_review:
            raise ValueError("a missing policy applicability date requires human review")
        return self


class PolicyIssueInput(BaseModel):
    """Ephemeral policy issue projection; it must never enter AgentGraphState."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    issue_id: UUID
    issue_summary: str = Field(min_length=1)
    product_area: str = Field(min_length=1)
    jurisdiction: str = Field(min_length=1)
    applicability_date: date | None
    applicability_date_basis: str | None
    supporting_evidence_ids: tuple[UUID, ...]


class PolicyAgentOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: Literal[AgentName.POLICY] = AgentName.POLICY
    issue_results: tuple[PolicyIssueResult, ...]
    evidence_proposal: ProposedEvidenceChangeSet | None
    status: AgentResultStatus


class CitedAnswerPart(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(min_length=1)
    citation_refs: tuple[str, ...]
    fact_status: str = Field(min_length=1)
    uncertainty_code: str | None = None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 CitedAnswerPart 所属的业务约束。
    # 3. 输出：返回签名约定的 'CitedAnswerPart'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def answer_is_grounded_or_explicitly_a_no_answer(self) -> "CitedAnswerPart":
        if self.fact_status != "no_answer" and not self.citation_refs:
            raise ValueError("a grounded answer part requires a citation reference")
        return self


class CaseQaAgentOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: Literal[AgentName.CASE_QA] = AgentName.CASE_QA
    parts: tuple[CitedAnswerPart, ...]
    gap_codes: tuple[str, ...]
    suggested_next_actions: tuple[str, ...]
    status: AgentResultStatus


class DraftCitationIntent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    claim_text: str = Field(min_length=1)
    evidence_ids: tuple[UUID, ...]
    policy_evidence_ids: tuple[UUID, ...]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 DraftCitationIntent 所属的业务约束。
    # 3. 输出：返回签名约定的 'DraftCitationIntent'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def has_support_for_the_claim(self) -> "DraftCitationIntent":
        if not self.evidence_ids and not self.policy_evidence_ids:
            raise ValueError("a draft citation intent requires evidence support")
        return self


class DraftSectionProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    section_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    text: str = Field(min_length=1)
    citation_intents: tuple[DraftCitationIntent, ...]


class DraftAgentProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: Literal[AgentName.DRAFT] = AgentName.DRAFT
    base_draft_version_id: UUID | None
    affected_section_ids: tuple[str, ...]
    preserved_section_ids: tuple[str, ...]
    generated_sections: tuple[DraftSectionProposal, ...]
    required_evidence_ids: tuple[UUID, ...]
    required_policy_evidence_ids: tuple[UUID, ...]
    prohibited_commitment_codes: tuple[str, ...]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 DraftAgentProposal 所属的业务约束。
    # 3. 输出：返回签名约定的 'DraftAgentProposal'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def sections_are_not_both_changed_and_preserved(self) -> "DraftAgentProposal":
        if set(self.affected_section_ids).intersection(self.preserved_section_ids):
            raise ValueError("a draft section cannot be both affected and preserved")
        return self


class SemanticFindingProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    finding_type: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    proposed_severity: Literal["low", "medium", "high", "critical"]
    draft_section_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    statement: str = Field(min_length=1)
    evidence_ids: tuple[UUID, ...]
    reason_code: str = Field(min_length=1)
    required_action: str = Field(min_length=1)
    suggested_wording: str | None = None


class ComplianceAgentProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: Literal[AgentName.COMPLIANCE] = AgentName.COMPLIANCE
    draft_version_id: UUID
    semantic_finding_proposals: tuple[SemanticFindingProposal, ...]
    repairable: bool
    requires_human_review: bool

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 ComplianceAgentProposal 所属的业务约束。
    # 3. 输出：返回签名约定的 'ComplianceAgentProposal'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def critical_findings_are_not_repairable(self) -> "ComplianceAgentProposal":
        if self.repairable and any(
            finding.proposed_severity == "critical" for finding in self.semantic_finding_proposals
        ):
            raise ValueError("critical compliance findings cannot be repairable")
        return self


type AgentOutput = Annotated[
    SupervisorPlanProposal
    | CaseFactsAgentOutput
    | PolicyAgentOutput
    | CaseQaAgentOutput
    | DraftAgentProposal
    | ComplianceAgentProposal,
    Field(discriminator="agent"),
]
