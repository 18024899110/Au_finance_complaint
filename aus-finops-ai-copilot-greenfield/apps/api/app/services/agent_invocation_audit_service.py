"""Append-only audit events for model and Tool Gateway invocations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import AgentModelInvocation, AgentToolInvocation
from apps.api.app.repositories.agent_harness_repository import (
    AgentHarnessRepository,
    HarnessConflictError,
)
from packages.schemas.agent_types import AgentDomainResultRef, TrustedRunContext
from packages.schemas.tool_types import AgentToolName


class ModelInvocationStart(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    call_id: UUID
    operation_id: UUID
    model_policy_id: UUID
    primary_model_configuration_id: UUID
    fallback_model_configuration_id: UUID | None
    prompt_bundle_id: UUID
    context_manifest_id: UUID
    output_schema_name: str = Field(min_length=1, max_length=128)
    output_schema_version: str = Field(min_length=1, max_length=64)
    input_fingerprint: str = Field(pattern=r"^[a-f0-9]{64,128}$")


class ModelInvocationFinish(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["completed", "failed", "cancelled"]
    actual_provider_id: str | None = Field(default=None, max_length=128)
    actual_deployment_id: str | None = Field(default=None, max_length=256)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    used_fallback: bool
    corrected_schema_once: bool
    failure_code: str | None = Field(default=None, max_length=64)
    output_fingerprint: str | None = Field(default=None, pattern=r"^[a-f0-9]{64,128}$")


class ToolInvocationStart(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    call_id: UUID
    operation_id: UUID
    tool_name: AgentToolName
    input_schema_name: str = Field(min_length=1, max_length=128)
    output_schema_name: str = Field(min_length=1, max_length=128)
    tool_configuration_id: UUID
    argument_fingerprint: str = Field(pattern=r"^[a-f0-9]{64,128}$")
    timeout_ms: int | None = Field(default=None, ge=1)
    retry_count: int = Field(default=0, ge=0)


class ToolInvocationFinish(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["completed", "not_configured", "capability_not_active", "failed"]
    result_refs: tuple[AgentDomainResultRef, ...]
    result_fingerprint: str | None = Field(default=None, pattern=r"^[a-f0-9]{64,128}$")
    failure_code: str | None = Field(default=None, max_length=64)


@dataclass(frozen=True, slots=True)
class ModelInvocationRef:
    invocation_id: UUID
    tenant_id: UUID
    run_id: UUID
    call_id: UUID
    status: Literal["started", "completed", "failed", "cancelled"]
    version: int = 1


@dataclass(frozen=True, slots=True)
class ToolInvocationRef:
    invocation_id: UUID
    tenant_id: UUID
    run_id: UUID
    call_id: UUID
    status: Literal["started", "completed", "not_configured", "capability_not_active", "failed"]


class AgentInvocationAuditService:
    """Never updates an invocation row; starts and finishes are separate events."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentInvocationAuditService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = AgentHarnessRepository(session)

    # 1. 输入：调用方传入的 self、context、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentInvocationAuditService 所属的业务约束。
    # 3. 输出：返回签名约定的 ModelInvocationRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def start_model_call(
        self, *, context: TrustedRunContext, request: ModelInvocationStart
    ) -> ModelInvocationRef:
        await self._repository.lock_run(
            tenant_id=context.tenant_id, case_id=context.case_id, run_id=context.run_id
        )
        existing = await self._repository.invocation_started(
            model=True,
            tenant_id=context.tenant_id,
            run_id=context.run_id,
            invocation_id=request.operation_id,
        )
        if existing is not None:
            if existing.call_id != request.call_id:
                raise HarnessConflictError("model operation ID was reused for another call")
            if not isinstance(existing, AgentModelInvocation):
                raise HarnessConflictError("model operation ID refers to a tool invocation")
            return _model_ref(existing, "started")
        record = AgentModelInvocation(
            invocation_id=request.operation_id,
            tenant_id=context.tenant_id,
            run_id=context.run_id,
            operation_id=request.operation_id,
            call_id=request.call_id,
            agent_name=context.agent.value,
            node_id=context.node_id.value,
            phase="started",
            status="started",
            model_policy_id=request.model_policy_id,
            primary_model_configuration_id=request.primary_model_configuration_id,
            fallback_model_configuration_id=request.fallback_model_configuration_id,
            prompt_bundle_id=request.prompt_bundle_id,
            context_manifest_id=request.context_manifest_id,
            output_schema_name=request.output_schema_name,
            output_schema_version=request.output_schema_version,
            input_fingerprint=request.input_fingerprint,
        )
        self._repository.add_invocation(record)
        await self._session.flush()
        return _model_ref(record, "started")

    # 1. 输入：调用方传入的 self、invocation、result。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentInvocationAuditService 所属的业务约束。
    # 3. 输出：返回签名约定的 ModelInvocationRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def finish_model_call(
        self, *, invocation: ModelInvocationRef, result: ModelInvocationFinish
    ) -> ModelInvocationRef:
        started = await self._repository.invocation_started(
            model=True,
            tenant_id=invocation.tenant_id,
            run_id=invocation.run_id,
            invocation_id=invocation.invocation_id,
        )
        if not isinstance(started, AgentModelInvocation) or started.call_id != invocation.call_id:
            raise HarnessConflictError("model invocation start record is unavailable")
        finished = await self._repository.invocation_finished(
            model=True,
            tenant_id=invocation.tenant_id,
            run_id=invocation.run_id,
            invocation_id=invocation.invocation_id,
        )
        if finished is not None:
            if finished.status != result.status:
                raise HarnessConflictError("model invocation already finished with another status")
            if not isinstance(finished, AgentModelInvocation):
                raise HarnessConflictError("model invocation finish record has an invalid type")
            return _model_ref(finished, result.status)
        record = AgentModelInvocation(
            invocation_id=started.invocation_id,
            tenant_id=started.tenant_id,
            run_id=started.run_id,
            operation_id=None,
            call_id=started.call_id,
            agent_name=started.agent_name,
            node_id=started.node_id,
            phase="finished",
            status=result.status,
            model_policy_id=started.model_policy_id,
            primary_model_configuration_id=started.primary_model_configuration_id,
            fallback_model_configuration_id=started.fallback_model_configuration_id,
            prompt_bundle_id=started.prompt_bundle_id,
            context_manifest_id=started.context_manifest_id,
            output_schema_name=started.output_schema_name,
            output_schema_version=started.output_schema_version,
            input_fingerprint=started.input_fingerprint,
            actual_provider_id=result.actual_provider_id,
            actual_deployment_id=result.actual_deployment_id,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            corrected_schema_once=result.corrected_schema_once,
            used_fallback=result.used_fallback,
            output_fingerprint=result.output_fingerprint,
            reason_code=result.failure_code,
        )
        self._repository.add_invocation(record)
        await self._session.flush()
        return _model_ref(record, result.status)

    # 1. 输入：调用方传入的 self、context、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentInvocationAuditService 所属的业务约束。
    # 3. 输出：返回签名约定的 ToolInvocationRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def start_tool_call(
        self, *, context: TrustedRunContext, request: ToolInvocationStart
    ) -> ToolInvocationRef:
        await self._repository.lock_run(
            tenant_id=context.tenant_id, case_id=context.case_id, run_id=context.run_id
        )
        existing = await self._repository.invocation_started(
            model=False,
            tenant_id=context.tenant_id,
            run_id=context.run_id,
            invocation_id=request.operation_id,
        )
        if existing is not None:
            if existing.call_id != request.call_id:
                raise HarnessConflictError("tool operation ID was reused for another call")
            if not isinstance(existing, AgentToolInvocation):
                raise HarnessConflictError("tool operation ID refers to a model invocation")
            return _tool_ref(existing, "started")
        record = AgentToolInvocation(
            invocation_id=request.operation_id,
            tenant_id=context.tenant_id,
            run_id=context.run_id,
            operation_id=request.operation_id,
            call_id=request.call_id,
            agent_name=context.agent.value,
            node_id=context.node_id.value,
            phase="started",
            status="started",
            tool_name=request.tool_name.value,
            input_schema_name=request.input_schema_name,
            output_schema_name=request.output_schema_name,
            tool_policy_id=context.runtime_configuration.tool_policy_id,
            tool_configuration_id=request.tool_configuration_id,
            argument_fingerprint=request.argument_fingerprint,
            timeout_ms=request.timeout_ms,
            retry_count=request.retry_count,
        )
        self._repository.add_invocation(record)
        await self._session.flush()
        return _tool_ref(record, "started")

    # 1. 输入：调用方传入的 self、invocation、result。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentInvocationAuditService 所属的业务约束。
    # 3. 输出：返回签名约定的 ToolInvocationRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def finish_tool_call(
        self, *, invocation: ToolInvocationRef, result: ToolInvocationFinish
    ) -> ToolInvocationRef:
        started = await self._repository.invocation_started(
            model=False,
            tenant_id=invocation.tenant_id,
            run_id=invocation.run_id,
            invocation_id=invocation.invocation_id,
        )
        if not isinstance(started, AgentToolInvocation) or started.call_id != invocation.call_id:
            raise HarnessConflictError("tool invocation start record is unavailable")
        finished = await self._repository.invocation_finished(
            model=False,
            tenant_id=invocation.tenant_id,
            run_id=invocation.run_id,
            invocation_id=invocation.invocation_id,
        )
        if finished is not None:
            if finished.status != result.status:
                raise HarnessConflictError("tool invocation already finished with another status")
            if not isinstance(finished, AgentToolInvocation):
                raise HarnessConflictError("tool invocation finish record has an invalid type")
            return _tool_ref(finished, result.status)
        record = AgentToolInvocation(
            invocation_id=started.invocation_id,
            tenant_id=started.tenant_id,
            run_id=started.run_id,
            operation_id=None,
            call_id=started.call_id,
            agent_name=started.agent_name,
            node_id=started.node_id,
            phase="finished",
            status=result.status,
            tool_name=started.tool_name,
            input_schema_name=started.input_schema_name,
            output_schema_name=started.output_schema_name,
            tool_policy_id=started.tool_policy_id,
            tool_configuration_id=started.tool_configuration_id,
            argument_fingerprint=started.argument_fingerprint,
            result_fingerprint=result.result_fingerprint,
            result_reference_count=len(result.result_refs),
            timeout_ms=started.timeout_ms,
            retry_count=started.retry_count,
            reason_code=result.failure_code,
        )
        self._repository.add_invocation(record)
        await self._session.flush()
        return _tool_ref(record, result.status)


# 1. 输入：调用方传入的 record、status。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ModelInvocationRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _model_ref(record: AgentModelInvocation, status: str) -> ModelInvocationRef:
    return ModelInvocationRef(
        invocation_id=record.invocation_id,
        tenant_id=record.tenant_id,
        run_id=record.run_id,
        call_id=record.call_id,
        status=cast_model_status(status),
    )


# 1. 输入：调用方传入的 record、status。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ToolInvocationRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _tool_ref(record: AgentToolInvocation, status: str) -> ToolInvocationRef:
    return ToolInvocationRef(
        invocation_id=record.invocation_id,
        tenant_id=record.tenant_id,
        run_id=record.run_id,
        call_id=record.call_id,
        status=cast_tool_status(status),
    )


# 1. 输入：调用方传入的 status。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Literal['started', 'completed', 'failed', 'cancelled']；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def cast_model_status(status: str) -> Literal["started", "completed", "failed", "cancelled"]:
    if status not in {"started", "completed", "failed", "cancelled"}:
        raise HarnessConflictError("invalid model invocation status")
    return cast(Literal["started", "completed", "failed", "cancelled"], status)


# 1. 输入：调用方传入的 status。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Literal['started', 'completed', 'not_configured', 'capability_not_active', 'failed']；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def cast_tool_status(
    status: str,
) -> Literal["started", "completed", "not_configured", "capability_not_active", "failed"]:
    if status not in {"started", "completed", "not_configured", "capability_not_active", "failed"}:
        raise HarnessConflictError("invalid tool invocation status")
    return cast(
        Literal["started", "completed", "not_configured", "capability_not_active", "failed"],
        status,
    )
