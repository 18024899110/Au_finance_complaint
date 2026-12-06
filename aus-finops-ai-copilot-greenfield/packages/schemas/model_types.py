"""Approved-model contracts; provider output stays in memory until schema validation."""

from enum import StrEnum
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.agent_types import AgentName
from packages.schemas.context_types import ContextManifestRef, EphemeralAgentContext


class ModelFailureCode(StrEnum):
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    TRANSIENT_PROVIDER = "transient_provider"
    INVALID_SCHEMA = "invalid_schema"
    CONTENT_BLOCKED = "content_blocked"
    CONFIGURATION_INVALID = "configuration_invalid"
    ALL_APPROVED_MODELS_UNAVAILABLE = "all_approved_models_unavailable"


class ApprovedModelTarget(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    provider_id: str = Field(min_length=1)
    deployment_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    region: str = Field(min_length=1)
    data_handling_policy_id: UUID
    configuration_version_id: UUID


class ModelCallPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: AgentName
    primary: ApprovedModelTarget
    fallback: ApprovedModelTarget | None
    timeout_ms: int = Field(ge=1)
    max_output_tokens: int = Field(ge=1)
    transient_retry_limit: int = Field(ge=0)
    schema_correction_limit: int = Field(ge=0, le=1)
    circuit_failure_threshold: int = Field(ge=1)
    circuit_reset_ms: int = Field(ge=1)
    output_schema_version: str = Field(min_length=1)


class StructuredModelRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    call_id: UUID
    agent: AgentName
    operation_id: UUID
    context_manifest: ContextManifestRef
    prompt_bundle_id: UUID
    output_schema_name: str = Field(min_length=1)


class ModelUsage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class StructuredModelResult(BaseModel):
    """Active-call result; ``parsed_output`` is not valid durable state."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    call_id: UUID
    parsed_output: object
    target: ApprovedModelTarget
    usage: ModelUsage
    corrected_schema_once: bool
    used_fallback: bool
    output_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class StructuredModelProvider(Protocol):
    # 1. 输入：调用方传入的 self、target、system_contract、untrusted_context、output_schema、timeout_ms、max_output_tokens。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 StructuredModelProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[BaseModel, ModelUsage]；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def invoke(
        self,
        *,
        target: ApprovedModelTarget,
        system_contract: str,
        untrusted_context: EphemeralAgentContext,
        output_schema: type[BaseModel],
        timeout_ms: int,
        max_output_tokens: int,
    ) -> tuple[BaseModel, ModelUsage]: ...
