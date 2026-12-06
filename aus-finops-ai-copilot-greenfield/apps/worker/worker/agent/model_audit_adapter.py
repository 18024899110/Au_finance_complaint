"""Bridge reference-only Model Gateway audit events into PostgreSQL."""

from __future__ import annotations

from typing import Literal, cast

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.services.agent_invocation_audit_service import (
    AgentInvocationAuditService,
    ModelInvocationFinish,
    ModelInvocationStart,
)
from packages.agent_harness.model_gateway import _input_fingerprint
from packages.schemas.agent_types import TrustedRunContext
from packages.schemas.model_types import (
    ApprovedModelTarget,
    ModelCallPolicy,
    ModelFailureCode,
    ModelUsage,
    StructuredModelRequest,
)


class PostgresModelInvocationAuditAdapter:
    """Writes ID/version/fingerprint records only; model inputs and outputs never cross this port."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresModelInvocationAuditAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, session: AsyncSession) -> None:
        self._service = AgentInvocationAuditService(session)

    # 1. 输入：调用方传入的 self、context、request、policy、input_fingerprint。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresModelInvocationAuditAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def started(
        self,
        *,
        context: TrustedRunContext,
        request: StructuredModelRequest,
        policy: ModelCallPolicy,
        input_fingerprint: str,
    ) -> None:
        await self._service.start_model_call(
            context=context,
            request=_start_request(request=request, policy=policy, input_fingerprint=input_fingerprint),
        )

    # 1. 输入：调用方传入的 self、context、request、policy、status、target、usage、used_fallback、corrected_schema_once、failure_code、output_fingerprint。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresModelInvocationAuditAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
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
    ) -> None:
        if status not in {"completed", "failed", "cancelled"}:
            raise ValueError("model audit status is invalid")
        invocation = await self._service.start_model_call(
            context=context,
            request=_start_request(
                request=request,
                policy=policy,
                input_fingerprint=_input_fingerprint(request),
            ),
        )
        await self._service.finish_model_call(
            invocation=invocation,
            result=ModelInvocationFinish(
                status=cast(Literal["completed", "failed", "cancelled"], status),
                actual_provider_id=target.provider_id if target else None,
                actual_deployment_id=target.deployment_id if target else None,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                used_fallback=used_fallback,
                corrected_schema_once=corrected_schema_once,
                failure_code=failure_code.value if failure_code else None,
                output_fingerprint=output_fingerprint,
            ),
        )


# 1. 输入：调用方传入的 request、policy、input_fingerprint。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ModelInvocationStart；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _start_request(
    *, request: StructuredModelRequest, policy: ModelCallPolicy, input_fingerprint: str
) -> ModelInvocationStart:
    return ModelInvocationStart(
        call_id=request.call_id,
        operation_id=request.operation_id,
        model_policy_id=policy.primary.configuration_version_id,
        primary_model_configuration_id=policy.primary.configuration_version_id,
        fallback_model_configuration_id=(
            policy.fallback.configuration_version_id if policy.fallback else None
        ),
        prompt_bundle_id=request.prompt_bundle_id,
        context_manifest_id=request.context_manifest.context_manifest_id,
        output_schema_name=request.output_schema_name,
        output_schema_version=policy.output_schema_version,
        input_fingerprint=input_fingerprint,
    )
