"""Tool Gateway input and ephemeral output contracts."""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.agent_types import AgentDomainResultRef


class AgentToolName(StrEnum):
    READ_RUN_SUMMARY = "read_run_summary"
    REQUEST_INTERRUPT = "request_interrupt"
    LIST_CASE_SOURCES = "list_case_sources"
    READ_CASE_SOURCE_BATCH = "read_case_source_batch"
    SEARCH_CURRENT_CASE = "search_current_case"
    PROPOSE_EVIDENCE_CHANGES = "propose_evidence_changes"
    QUERY_STRUCTURED_DATA = "query_structured_data"
    SEARCH_TENANT_POLICY = "search_tenant_policy"
    SEARCH_OFFICIAL_POLICY = "search_official_policy"
    GET_POLICY_VERSION = "get_policy_version"
    PROPOSE_POLICY_EVIDENCE = "propose_policy_evidence"
    READ_CASE_PROJECTION = "read_case_projection"
    READ_EVIDENCE = "read_evidence"
    READ_DRAFT_DIFF = "read_draft_diff"
    SEARCH_CURRENT_CASE_READONLY = "search_current_case_readonly"
    SEARCH_TENANT_CASE_EXPERIENCES = "search_tenant_case_experiences"
    READ_ALLOWED_EVIDENCE = "read_allowed_evidence"
    READ_POLICY_EVIDENCE = "read_policy_evidence"
    CREATE_DRAFT_CANDIDATE = "create_draft_candidate"
    READ_FULL_DRAFT_BUNDLE = "read_full_draft_bundle"
    READ_USED_EXPERIENCE_REFERENCES = "read_used_experience_references"
    RUN_DETERMINISTIC_CHECKS = "run_deterministic_checks"
    PROPOSE_FINDINGS = "propose_findings"


_FORBIDDEN_SCOPE_KEYS = frozenset(
    {
        "tenantid",
        "caseid",
        "runid",
        "turnid",
        "actorid",
        "scope",
        "filter",
        "collection",
    }
)


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _contains_model_supplied_scope(value: object) -> bool:
    if isinstance(value, dict):
        for key, nested_value in value.items():
            normalized_key = "".join(character for character in str(key).lower() if character.isalnum())
            if normalized_key in _FORBIDDEN_SCOPE_KEYS or _contains_model_supplied_scope(nested_value):
                return True
    elif isinstance(value, (list, tuple)):
        return any(_contains_model_supplied_scope(item) for item in value)
    return False


class AgentToolCall(BaseModel):
    """Model-requested arguments without trusted scope values.

    Arguments are ephemeral until Tool Gateway validates and invokes the configured tool.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    call_id: UUID
    tool_name: AgentToolName
    arguments: dict[str, object]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 AgentToolCall 所属的业务约束。
    # 3. 输出：返回签名约定的 'AgentToolCall'；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def arguments_cannot_supply_scope(self) -> "AgentToolCall":
        if _contains_model_supplied_scope(self.arguments):
            raise ValueError("tool scope is injected by the gateway")
        return self


class ToolCallPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    timeout_ms: int = Field(ge=1)
    transient_retry_limit: int = Field(ge=0)
    circuit_failure_threshold: int = Field(ge=1)
    circuit_reset_ms: int = Field(ge=1)


class ToolExecutionResult(BaseModel):
    """Active-loop-only result. ``untrusted_payload`` is prohibited from persistence."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    call_id: UUID
    tool_name: AgentToolName
    status: Literal["completed", "not_configured", "capability_not_active", "failed"]
    untrusted_payload: object | None = None
    result_refs: tuple[AgentDomainResultRef, ...] = Field(default_factory=tuple)
    output_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
