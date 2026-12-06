"""PostgreSQL adapters for Tool Gateway budget, cancellation, and audit ports."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import AgentRun, AgentRunStatus
from apps.api.app.services.agent_budget_service import (
    AgentBudgetService,
    budget_charge_operation_id,
)
from apps.api.app.services.agent_invocation_audit_service import (
    AgentInvocationAuditService,
    ToolInvocationFinish,
    ToolInvocationStart,
)
from packages.agent_harness.budgets import BudgetCapacityUnavailable
from packages.agent_harness.tool_gateway import ToolGateway, ToolGatewayPolicy
from packages.agent_harness.tool_registry import AgentToolRegistry, TypedToolHandler
from packages.schemas.agent_types import TrustedRunContext
from packages.schemas.budget_types import BudgetChargeRequest, BudgetDimension
from packages.schemas.tool_types import AgentToolName, ToolExecutionResult


# 1. 输入：调用方传入的 session、policy、experience_tool。
# 2. 逻辑：组装任务、投影或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ToolGateway；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def build_plan05_tool_gateway(
    *,
    session: AsyncSession,
    policy: ToolGatewayPolicy,
    experience_tool: TypedToolHandler | None = None,
) -> ToolGateway:
    """Compose the only Tool Gateway; unactivated experience retrieval remains fail closed."""
    from apps.worker.worker.agent.domain_tools import plan05_disabled_handlers

    handlers: tuple[TypedToolHandler, ...] = plan05_disabled_handlers()
    if experience_tool is not None:
        handlers = tuple(
            handler
            for handler in handlers
            if handler.name is not AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES
        ) + (experience_tool,)
    return ToolGateway(
        registry=AgentToolRegistry(handlers),
        budget=PostgresToolBudgetAdapter(session),
        cancellation=PostgresToolCancellationAdapter(session),
        audit=PostgresToolAuditAdapter(session),
        policy=policy,
    )


class PostgresToolBudgetAdapter:
    """Charges exactly one Tool-call budget unit for a stable child operation."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresToolBudgetAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, session: AsyncSession) -> None:
        self._service = AgentBudgetService(session)

    # 1. 输入：调用方传入的 self、context、call_id、tool_name。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresToolBudgetAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def reserve(
        self, *, context: TrustedRunContext, call_id: UUID, tool_name: AgentToolName
    ) -> bool:
        del call_id, tool_name
        try:
            snapshot = await self._service.check_capacity(
                context=context,
                dimension=BudgetDimension.TOOL_CALLS,
                required_amount=1,
            )
        except BudgetCapacityUnavailable:
            return False
        result = await self._service.charge(
            context=context,
            request=BudgetChargeRequest(
                operation_id=budget_charge_operation_id(
                    parent_operation_id=context.operation_id,
                    dimension=BudgetDimension.TOOL_CALLS,
                ),
                dimension=BudgetDimension.TOOL_CALLS,
                amount=1,
                agent=context.agent,
                node_id=context.node_id.value,
            ),
            expected_version=snapshot.version,
        )
        return result.accepted


class PostgresToolCancellationAdapter:
    """Checks durable cancellation state; a missing scoped Run is treated as cancelled."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresToolCancellationAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、context。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 PostgresToolCancellationAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def is_cancelled(self, *, context: TrustedRunContext) -> bool:
        status = await self._session.scalar(
            select(AgentRun.status).where(
                AgentRun.tenant_id == context.tenant_id,
                AgentRun.case_id == context.case_id,
                AgentRun.run_id == context.run_id,
            )
        )
        return status is None or status in {
            AgentRunStatus.CANCELLING,
            AgentRunStatus.CANCELLED,
        }


class PostgresToolAuditAdapter:
    """Persists only immutable reference/fingerprint Tool invocation events."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresToolAuditAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, session: AsyncSession) -> None:
        self._service = AgentInvocationAuditService(session)

    # 1. 输入：调用方传入的 self、context、call_id、tool_name、input_schema_name、output_schema_name、argument_fingerprint、policy。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresToolAuditAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def started(
        self,
        *,
        context: TrustedRunContext,
        call_id: UUID,
        tool_name: AgentToolName,
        input_schema_name: str,
        output_schema_name: str,
        argument_fingerprint: str,
        policy: ToolGatewayPolicy,
    ) -> None:
        await self._service.start_tool_call(
            context=context,
            request=ToolInvocationStart(
                call_id=call_id,
                operation_id=context.operation_id,
                tool_name=tool_name,
                input_schema_name=input_schema_name,
                output_schema_name=output_schema_name,
                tool_configuration_id=policy.tool_configuration_id,
                argument_fingerprint=argument_fingerprint,
                timeout_ms=policy.timeout_ms,
                retry_count=0,
            ),
        )

    # 1. 输入：调用方传入的 self、context、call_id、result、failure_code。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresToolAuditAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def finished(
        self,
        *,
        context: TrustedRunContext,
        call_id: UUID,
        result: ToolExecutionResult,
        failure_code: str | None,
    ) -> None:
        invocation = await self._service.start_tool_call(
            context=context,
            request=ToolInvocationStart(
                call_id=call_id,
                operation_id=context.operation_id,
                tool_name=result.tool_name,
                input_schema_name="unknown",
                output_schema_name="unknown",
                tool_configuration_id=context.runtime_configuration.tool_policy_id,
                argument_fingerprint="0" * 64,
            ),
        )
        await self._service.finish_tool_call(
            invocation=invocation,
            result=ToolInvocationFinish(
                status=result.status,
                result_refs=result.result_refs,
                result_fingerprint=result.output_fingerprint,
                failure_code=failure_code,
            ),
        )
