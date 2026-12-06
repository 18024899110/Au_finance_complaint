"""Bounded, approved structured-model invocation without durable content payloads."""

from __future__ import annotations

import hashlib
import json
from typing import Protocol

from pydantic import BaseModel, ValidationError

from packages.agent_harness.guardrails import require_safe_model_inputs
from packages.agent_harness.model_registry import ApprovedModelRegistry, ModelProviderNotConfigured
from packages.schemas.agent_types import TrustedRunContext
from packages.schemas.model_types import (
    ApprovedModelTarget,
    ModelCallPolicy,
    ModelFailureCode,
    ModelUsage,
    StructuredModelRequest,
    StructuredModelResult,
)


class ModelProviderFailure(RuntimeError):
    # 1. 输入：调用方传入的 self、code。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ModelProviderFailure 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, code: ModelFailureCode) -> None:
        super().__init__(code.value)
        self.code = code


class ModelGatewayUnavailable(RuntimeError):
    # 1. 输入：调用方传入的 self、code。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ModelGatewayUnavailable 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, code: ModelFailureCode) -> None:
        super().__init__(code.value)
        self.code = code


class CircuitBreakerStore(Protocol):
    # 1. 输入：调用方传入的 self、dependency_key、policy_version。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 CircuitBreakerStore 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def allow(self, *, dependency_key: str, policy_version: str) -> bool: ...

    # 1. 输入：调用方传入的 self、dependency_key、policy_version。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 CircuitBreakerStore 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def record_success(self, *, dependency_key: str, policy_version: str) -> None: ...

    # 1. 输入：调用方传入的 self、dependency_key、policy_version、failure_threshold、reset_ms。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 CircuitBreakerStore 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def record_failure(
        self,
        *,
        dependency_key: str,
        policy_version: str,
        failure_threshold: int,
        reset_ms: int,
    ) -> None: ...


class ModelInvocationAuditPort(Protocol):
    # 1. 输入：调用方传入的 self、context、request、policy、input_fingerprint。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ModelInvocationAuditPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def started(
        self,
        *,
        context: TrustedRunContext,
        request: StructuredModelRequest,
        policy: ModelCallPolicy,
        input_fingerprint: str,
    ) -> None: ...

    # 1. 输入：调用方传入的 self、context、request、policy、status、target、usage、used_fallback、corrected_schema_once、failure_code、output_fingerprint。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ModelInvocationAuditPort 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def finished(
        self,
        *,
        context: TrustedRunContext,
        request: StructuredModelRequest,
        policy: ModelCallPolicy,
        status: str,
        target: ApprovedModelTarget | None,
        usage: ModelUsage,
        used_fallback: bool,
        corrected_schema_once: bool,
        failure_code: ModelFailureCode | None,
        output_fingerprint: str | None,
    ) -> None: ...


class ModelGateway:
    """Executes an approved primary/fallback model path with finite retries only."""

    # 1. 输入：调用方传入的 self、registry、circuit_breaker、audit。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ModelGateway 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(
        self,
        *,
        registry: ApprovedModelRegistry,
        circuit_breaker: CircuitBreakerStore,
        audit: ModelInvocationAuditPort,
    ) -> None:
        self._registry = registry
        self._circuit_breaker = circuit_breaker
        self._audit = audit

    # 1. 输入：调用方传入的 self、context、request、call_policy、system_contract、ephemeral_context、output_schema。
    # 2. 逻辑：通过受控网关调用模型或工具，并遵守 ModelGateway 所属的业务约束。
    # 3. 输出：返回签名约定的 StructuredModelResult；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def invoke_structured(
        self,
        *,
        context: TrustedRunContext,
        request: StructuredModelRequest,
        call_policy: ModelCallPolicy,
        system_contract: str,
        ephemeral_context: object,
        output_schema: type[BaseModel],
    ) -> StructuredModelResult:
        from packages.schemas.context_types import EphemeralAgentContext

        if not isinstance(ephemeral_context, EphemeralAgentContext):
            raise TypeError("model context must be an ephemeral Agent context")
        self._validate_request(context=context, request=request, call_policy=call_policy,
                               ephemeral_context=ephemeral_context)
        require_safe_model_inputs(system_contract=system_contract, context=ephemeral_context)
        input_fingerprint = _input_fingerprint(request)
        await self._audit.started(
            context=context, request=request, policy=call_policy, input_fingerprint=input_fingerprint
        )
        try:
            primary = await self._try_target(
                context=context,
                request=request,
                policy=call_policy,
                target=call_policy.primary,
                system_contract=system_contract,
                ephemeral_context=ephemeral_context,
                output_schema=output_schema,
            )
        except ModelGatewayUnavailable as error:
            await self._failed_audit(
                context=context, request=request, policy=call_policy, failure_code=error.code
            )
            raise
        if primary is not None:
            return await self._success(
                context=context,
                request=request,
                policy=call_policy,
                result=primary,
                used_fallback=False,
            )
        if call_policy.fallback is not None:
            try:
                fallback = await self._try_target(
                    context=context,
                    request=request,
                    policy=call_policy,
                    target=call_policy.fallback,
                    system_contract=system_contract,
                    ephemeral_context=ephemeral_context,
                    output_schema=output_schema,
                )
            except ModelGatewayUnavailable as error:
                await self._failed_audit(
                    context=context, request=request, policy=call_policy, failure_code=error.code
                )
                raise
            if fallback is not None:
                return await self._success(
                    context=context,
                    request=request,
                    policy=call_policy,
                    result=fallback,
                    used_fallback=True,
                )
        await self._failed_audit(
            context=context,
            request=request,
            policy=call_policy,
            failure_code=ModelFailureCode.ALL_APPROVED_MODELS_UNAVAILABLE,
        )
        raise ModelGatewayUnavailable(ModelFailureCode.ALL_APPROVED_MODELS_UNAVAILABLE)

    # 1. 输入：调用方传入的 self、context、request、call_policy、ephemeral_context。
    # 2. 逻辑：验证输入和业务约束，并遵守 ModelGateway 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def _validate_request(
        self,
        *,
        context: TrustedRunContext,
        request: StructuredModelRequest,
        call_policy: ModelCallPolicy,
        ephemeral_context: object,
    ) -> None:
        from packages.schemas.context_types import EphemeralAgentContext

        assert isinstance(ephemeral_context, EphemeralAgentContext)
        if request.agent is not context.agent or call_policy.agent is not context.agent:
            raise ValueError("model request and policy must match the trusted Agent")
        if request.operation_id != context.operation_id:
            raise ValueError("model request must use the trusted operation ID")
        if request.prompt_bundle_id != context.runtime_configuration.prompt_bundle_id:
            raise ValueError("model request must use the trusted prompt bundle")
        if request.context_manifest.context_manifest_id != ephemeral_context.manifest.context_manifest_id:
            raise ValueError("model context manifest does not match the request")
        if ephemeral_context.agent is not context.agent:
            raise ValueError("model context is not scoped to the trusted Agent")

    # 1. 输入：调用方传入的 self、context、request、policy、target、system_contract、ephemeral_context、output_schema。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ModelGateway 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[BaseModel, ApprovedModelTarget, ModelUsage, bool] | None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def _try_target(
        self,
        *,
        context: TrustedRunContext,
        request: StructuredModelRequest,
        policy: ModelCallPolicy,
        target: ApprovedModelTarget,
        system_contract: str,
        ephemeral_context: object,
        output_schema: type[BaseModel],
    ) -> tuple[BaseModel, ApprovedModelTarget, ModelUsage, bool] | None:
        from packages.schemas.context_types import EphemeralAgentContext

        assert isinstance(ephemeral_context, EphemeralAgentContext)
        dependency_key = str(target.configuration_version_id)
        try:
            provider = self._registry.provider_for(call_policy=policy, target=target)
            allowed = await self._circuit_breaker.allow(
                dependency_key=dependency_key, policy_version=policy.output_schema_version
            )
        except ModelProviderNotConfigured:
            return None
        if not allowed:
            return None
        corrected = False
        for attempt in range(policy.transient_retry_limit + 1):
            try:
                output, usage = await provider.invoke(
                    target=target,
                    system_contract=system_contract,
                    untrusted_context=ephemeral_context,
                    output_schema=output_schema,
                    timeout_ms=policy.timeout_ms,
                    max_output_tokens=policy.max_output_tokens,
                )
                try:
                    parsed = output_schema.model_validate(_serializable_output(output))
                except ValidationError:
                    if corrected or policy.schema_correction_limit == 0:
                        await self._record_failure(target=target, policy=policy)
                        return None
                    corrected = True
                    continue
                await self._circuit_breaker.record_success(
                    dependency_key=dependency_key, policy_version=policy.output_schema_version
                )
                return parsed, target, usage, corrected
            except ModelProviderFailure as error:
                if error.code is ModelFailureCode.CONTENT_BLOCKED:
                    await self._record_failure(target=target, policy=policy)
                    raise ModelGatewayUnavailable(error.code) from error
                if error.code not in {
                    ModelFailureCode.TIMEOUT,
                    ModelFailureCode.RATE_LIMITED,
                    ModelFailureCode.TRANSIENT_PROVIDER,
                } or attempt == policy.transient_retry_limit:
                    await self._record_failure(target=target, policy=policy)
                    return None
        return None

    # 1. 输入：调用方传入的 self、context、request、policy、result、used_fallback。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ModelGateway 所属的业务约束。
    # 3. 输出：返回签名约定的 StructuredModelResult；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def _success(
        self,
        *,
        context: TrustedRunContext,
        request: StructuredModelRequest,
        policy: ModelCallPolicy,
        result: tuple[BaseModel, ApprovedModelTarget, ModelUsage, bool],
        used_fallback: bool,
    ) -> StructuredModelResult:
        parsed, target, usage, corrected = result
        fingerprint = _output_fingerprint(parsed)
        await self._audit.finished(
            context=context,
            request=request,
            policy=policy,
            status="completed",
            target=target,
            usage=usage,
            used_fallback=used_fallback,
            corrected_schema_once=corrected,
            failure_code=None,
            output_fingerprint=fingerprint,
        )
        return StructuredModelResult(
            call_id=request.call_id,
            parsed_output=parsed,
            target=target,
            usage=usage,
            corrected_schema_once=corrected,
            used_fallback=used_fallback,
            output_fingerprint=fingerprint,
        )

    # 1. 输入：调用方传入的 self、target、policy。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ModelGateway 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def _record_failure(self, *, target: ApprovedModelTarget, policy: ModelCallPolicy) -> None:
        await self._circuit_breaker.record_failure(
            dependency_key=str(target.configuration_version_id),
            policy_version=policy.output_schema_version,
            failure_threshold=policy.circuit_failure_threshold,
            reset_ms=policy.circuit_reset_ms,
        )

    # 1. 输入：调用方传入的 self、context、request、policy、failure_code。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 ModelGateway 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def _failed_audit(
        self,
        *,
        context: TrustedRunContext,
        request: StructuredModelRequest,
        policy: ModelCallPolicy,
        failure_code: ModelFailureCode,
    ) -> None:
        await self._audit.finished(
            context=context,
            request=request,
            policy=policy,
            status="failed",
            target=None,
            usage=ModelUsage(input_tokens=0, output_tokens=0),
            used_fallback=False,
            corrected_schema_once=False,
            failure_code=failure_code,
            output_fingerprint=None,
        )


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _serializable_output(value: BaseModel) -> object:
    return value.model_dump(mode="json")


# 1. 输入：调用方传入的 request。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _input_fingerprint(request: StructuredModelRequest) -> str:
    payload = {
        "call_id": str(request.call_id),
        "agent": request.agent.value,
        "operation_id": str(request.operation_id),
        "manifest_hash": request.context_manifest.manifest_hash,
        "prompt_bundle_id": str(request.prompt_bundle_id),
        "output_schema_name": request.output_schema_name,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


# 1. 输入：调用方传入的 output。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _output_fingerprint(output: BaseModel) -> str:
    encoded = output.model_dump_json(exclude_none=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
