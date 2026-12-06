"""Ephemeral per-call Agent context contracts.

The ``text`` fields are intentionally local-call values.  They must never be accepted by
``AgentGraphState`` or written to checkpoint, audit, logging, SSE, or manifest records.
"""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.agent_types import AgentName


class ContextSectionKind(StrEnum):
    ROLE_CONTRACT = "role_contract"
    CURRENT_REQUEST = "current_request"
    DURABLE_PROJECTION = "durable_projection"
    TRUSTED_SUMMARY = "trusted_summary"
    RECENT_TURNS = "recent_turns"
    RETRIEVAL_CONTEXT = "retrieval_context"
    NON_AUTHORITATIVE_EXPERIENCE = "non_authoritative_experience"


class ContextReference(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    object_type: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    object_id: UUID
    version: int = Field(ge=1)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_boundary: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")


class ContextManifestRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    context_manifest_id: UUID
    agent: AgentName
    prompt_bundle_id: UUID
    context_policy_id: UUID
    tokenizer_version: str = Field(min_length=1)
    reference_count: int = Field(ge=0)
    token_count: int = Field(ge=0)
    manifest_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class EphemeralContextSection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ContextSectionKind
    instruction_priority: Literal["system_contract", "trusted_state", "untrusted_data"]
    text: str
    references: tuple[ContextReference, ...] = Field(default_factory=tuple)
    token_count: int = Field(ge=0)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 EphemeralContextSection 所属的业务约束。
    # 3. 输出：返回签名约定的 'EphemeralContextSection'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def preserves_instruction_and_data_separation(self) -> "EphemeralContextSection":
        expected_priority = {
            ContextSectionKind.ROLE_CONTRACT: "system_contract",
            ContextSectionKind.CURRENT_REQUEST: "untrusted_data",
            ContextSectionKind.DURABLE_PROJECTION: "trusted_state",
            ContextSectionKind.TRUSTED_SUMMARY: "trusted_state",
            ContextSectionKind.RECENT_TURNS: "trusted_state",
            ContextSectionKind.RETRIEVAL_CONTEXT: "untrusted_data",
            ContextSectionKind.NON_AUTHORITATIVE_EXPERIENCE: "untrusted_data",
        }[self.kind]
        if self.instruction_priority != expected_priority:
            raise ValueError("context section priority must match its trust boundary")
        return self


class EphemeralAgentContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: AgentName
    sections: tuple[EphemeralContextSection, ...]
    total_tokens: int = Field(ge=0)
    manifest: ContextManifestRef

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 EphemeralAgentContext 所属的业务约束。
    # 3. 输出：返回签名约定的 'EphemeralAgentContext'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def matches_manifest_and_agent_boundaries(self) -> "EphemeralAgentContext":
        if self.agent is not self.manifest.agent:
            raise ValueError("context manifest Agent must match context Agent")
        if self.total_tokens != sum(section.token_count for section in self.sections):
            raise ValueError("context total tokens must equal its section token counts")
        has_experience = any(
            section.kind is ContextSectionKind.NON_AUTHORITATIVE_EXPERIENCE
            for section in self.sections
        )
        if has_experience and self.agent not in {AgentName.CASE_QA, AgentName.DRAFT}:
            raise ValueError("only Case Q&A and Draft may receive non-authoritative experience")
        return self
