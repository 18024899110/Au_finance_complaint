"""Fail-closed capability checks for interactive Agent Runs."""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.agent_types import AgentRuntimeConfigurationRef


class AgentCapability(StrEnum):
    PLAN05_HARNESS = "plan05_harness"
    FACTS_DOMAIN = "facts_domain"
    POLICY_DOMAIN = "policy_domain"
    DRAFT_DOMAIN = "draft_domain"
    CITATION_DOMAIN = "citation_domain"
    COMPLIANCE_DOMAIN = "compliance_domain"
    EXPERIENCE_DOMAIN = "experience_domain"


REQUIRED_INTERACTIVE_CAPABILITIES = frozenset(
    {
        AgentCapability.PLAN05_HARNESS,
        AgentCapability.FACTS_DOMAIN,
        AgentCapability.POLICY_DOMAIN,
        AgentCapability.DRAFT_DOMAIN,
        AgentCapability.CITATION_DOMAIN,
        AgentCapability.COMPLIANCE_DOMAIN,
    }
)


class ActivationEvidenceKind(StrEnum):
    PLAN01_EXPERIMENT_PROTOCOL = "plan01_experiment_protocol"
    PLAN05_GRAPH_VALIDATION = "plan05_graph_validation"
    PLAN06_DRAFT_COMPLIANCE_GOLD_REPORT = "plan06_draft_compliance_gold_report"
    MODEL_CONFIGURATION_APPROVAL = "model_configuration_approval"
    RENDERER_DEPENDENCY_VALIDATION = "renderer_dependency_validation"
    CHECKPOINTER_VALIDATION = "checkpointer_validation"
    MIGRATION_REHEARSAL = "migration_rehearsal"
    END_TO_END_VALIDATION = "end_to_end_validation"
    SECURITY_VALIDATION = "security_validation"
    BUSINESS_UAT_APPROVAL = "business_uat_approval"
    CONTROLLED_ENABLEMENT_APPROVAL = "controlled_enablement_approval"


class ActivationEvidenceSubject(BaseModel):
    """Hashes that must be jointly reviewed before Plan 06 can be enabled."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    configuration_bundle_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    template_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    citation_ruleset_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    deterministic_compliance_ruleset_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    semantic_compliance_evaluator_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    dataset_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    experiment_protocol_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    renderer_dependency_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    checkpointer_dependency_hash: str = Field(pattern=r"^[a-f0-9]{64}$")

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ActivationEvidenceSubject 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def content_hash(self) -> str:
        encoded = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("ascii")
        return hashlib.sha256(encoded).hexdigest()


class ActivationEvidenceRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ActivationEvidenceKind
    artifact_id: str = Field(min_length=1)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    validated_subject_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class RuntimeActivationEvidence(BaseModel):
    """Approval references only; an evidence record cannot enable a capability by itself."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: ActivationEvidenceSubject
    validated_subject_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence: tuple[ActivationEvidenceRef, ...]

    # 1. 输入：调用方传入的 cls。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 RuntimeActivationEvidence 所属的业务约束。
    # 3. 输出：返回签名约定的 frozenset[ActivationEvidenceKind]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @classmethod
    def required_kinds(cls) -> frozenset[ActivationEvidenceKind]:
        return frozenset(ActivationEvidenceKind)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 RuntimeActivationEvidence 所属的业务约束。
    # 3. 输出：返回签名约定的 RuntimeActivationEvidence；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @model_validator(mode="after")
    def binds_all_required_evidence_to_the_exact_subject(self) -> RuntimeActivationEvidence:
        subject_hash = self.subject.content_hash()
        if self.validated_subject_hash != subject_hash:
            raise ValueError("activation evidence subject hash does not match its content")
        kinds = {reference.kind for reference in self.evidence}
        if kinds != self.required_kinds() or len(kinds) != len(self.evidence):
            raise ValueError("activation evidence must contain each required evidence kind exactly once")
        if any(reference.validated_subject_hash != subject_hash for reference in self.evidence):
            raise ValueError("activation evidence reference binds a different subject")
        return self


class CapabilitySnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    activation_id: UUID
    active: frozenset[AgentCapability]
    configuration_refs: AgentRuntimeConfigurationRef
    snapshot_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    activation_evidence: RuntimeActivationEvidence | None = None


class AgentCapabilityUnavailable(RuntimeError):
    # 1. 输入：调用方传入的 self、missing。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 AgentCapabilityUnavailable 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, missing: frozenset[AgentCapability]) -> None:
        super().__init__("Required Agent capabilities are not active")
        self.missing = missing

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 AgentCapabilityUnavailable 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @property
    def blocker_codes(self) -> tuple[str, ...]:
        return tuple(f"{capability.value}_inactive" for capability in sorted(self.missing))


# 1. 输入：调用方传入的 snapshot。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def require_interactive_capabilities(snapshot: CapabilitySnapshot) -> None:
    missing = REQUIRED_INTERACTIVE_CAPABILITIES.difference(snapshot.active)
    if missing:
        raise AgentCapabilityUnavailable(frozenset(missing))


# 1. 输入：调用方传入的 snapshot。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 RuntimeActivationEvidence；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def require_plan06_activation_evidence(snapshot: CapabilitySnapshot) -> RuntimeActivationEvidence:
    evidence = snapshot.activation_evidence
    if evidence is None:
        raise AgentCapabilityUnavailable(REQUIRED_INTERACTIVE_CAPABILITIES)
    if evidence.subject.configuration_bundle_hash != snapshot.configuration_refs.bundle_hash:
        raise AgentCapabilityUnavailable(REQUIRED_INTERACTIVE_CAPABILITIES)
    return evidence
