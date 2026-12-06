"""Transactional Agent-budget service backed by the immutable event ledger."""

from __future__ import annotations

from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import AgentBudgetAccount
from apps.api.app.repositories.agent_harness_repository import (
    AgentHarnessRepository,
    HarnessConflictError,
)
from packages.agent_harness.budgets import (
    AgentBudgetChargeResult,
    BudgetCapacityUnavailable,
    BudgetPolicyInvalid,
    budget_limits_hash,
    effective_budget_limits,
    snapshot_for_usage,
)
from packages.schemas.agent_types import TrustedRunContext
from packages.schemas.budget_types import (
    BudgetChargeRequest,
    BudgetDimension,
    BudgetLimits,
    BudgetSnapshotRef,
)


class AgentBudgetService:
    """Creates one durable budget account and charges it with CAS and idempotency."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentBudgetService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = AgentHarnessRepository(session)

    # 1. 输入：调用方传入的 self、context、platform_limits、tenant_limits。
    # 2. 逻辑：创建新的领域记录，并遵守 AgentBudgetService 所属的业务约束。
    # 3. 输出：返回签名约定的 BudgetSnapshotRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def create_account(
        self,
        *,
        context: TrustedRunContext,
        platform_limits: BudgetLimits,
        tenant_limits: BudgetLimits,
    ) -> BudgetSnapshotRef:
        effective = effective_budget_limits(platform=platform_limits, tenant=tenant_limits)
        limits_hash = budget_limits_hash(effective)
        run = await self._repository.lock_run(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            run_id=context.run_id,
        )
        account = await self._repository.get_budget_account(
            tenant_id=context.tenant_id, run_id=context.run_id, lock=True
        )
        if account is None:
            account = AgentBudgetAccount(
                tenant_id=context.tenant_id,
                run_id=context.run_id,
                budget_policy_id=context.runtime_configuration.budget_policy_id,
                limits_hash=limits_hash,
                effective_limits=_serialize_limits(effective),
                version=1,
            )
            self._repository.add_budget_account(account)
            await self._session.flush()
            run.budget_account_id = account.budget_account_id
            await self._session.flush()
        elif (
            account.budget_policy_id != context.runtime_configuration.budget_policy_id
            or account.limits_hash != limits_hash
            or account.effective_limits != _serialize_limits(effective)
        ):
            raise HarnessConflictError("Run already has a different immutable budget account")
        return _snapshot(account, effective)

    # 1. 输入：调用方传入的 self、context、dimension、required_amount。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentBudgetService 所属的业务约束。
    # 3. 输出：返回签名约定的 BudgetSnapshotRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def check_capacity(
        self,
        *,
        context: TrustedRunContext,
        dimension: BudgetDimension,
        required_amount: int,
    ) -> BudgetSnapshotRef:
        if required_amount < 1:
            raise ValueError("required budget capacity must be positive")
        account, limits = await self._account_and_limits(context=context, lock=True)
        snapshot = _snapshot(account, limits)
        if snapshot.remaining[dimension] < required_amount:
            raise BudgetCapacityUnavailable(snapshot, dimension)
        return snapshot

    # 1. 输入：调用方传入的 self、context、request、expected_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentBudgetService 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentBudgetChargeResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def charge(
        self,
        *,
        context: TrustedRunContext,
        request: BudgetChargeRequest,
        expected_version: int,
    ) -> AgentBudgetChargeResult:
        if request.operation_id != budget_charge_operation_id(
            parent_operation_id=context.operation_id, dimension=request.dimension
        ):
            raise ValueError("budget charge must use the trusted derived operation ID")
        if request.agent is not context.agent or request.node_id != context.node_id.value:
            raise ValueError("budget charge must match the trusted Agent node")
        account, limits = await self._account_and_limits(context=context, lock=True)
        before_event = await self._repository.budget_event_for_operation(
            tenant_id=context.tenant_id, operation_id=request.operation_id
        )
        result = await self._repository.charge_budget(
            tenant_id=context.tenant_id,
            account_id=account.budget_account_id,
            expected_version=expected_version,
            operation_id=request.operation_id,
            dimension=request.dimension,
            amount=request.amount,
            limit=limits.values[request.dimension],
            agent_name=request.agent.value,
            node_id=request.node_id,
        )
        refreshed, refreshed_limits = await self._account_and_limits(context=context, lock=False)
        return AgentBudgetChargeResult(
            accepted=result.accepted,
            duplicate_operation=before_event is not None,
            snapshot=_snapshot(
                refreshed,
                refreshed_limits,
                request.dimension if result.exhausted else None,
            ),
        )

    # 1. 输入：调用方传入的 self、context、lock。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentBudgetService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[AgentBudgetAccount, BudgetLimits]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _account_and_limits(
        self, *, context: TrustedRunContext, lock: bool
    ) -> tuple[AgentBudgetAccount, BudgetLimits]:
        account = await self._repository.get_budget_account(
            tenant_id=context.tenant_id, run_id=context.run_id, lock=lock
        )
        if account is None:
            raise LookupError("agent_budget_account_not_found")
        if account.budget_policy_id != context.runtime_configuration.budget_policy_id:
            raise HarnessConflictError("budget account does not match the Run configuration")
        limits = _deserialize_limits(account.effective_limits)
        if account.limits_hash != budget_limits_hash(limits):
            raise BudgetPolicyInvalid("budget account limits hash is invalid")
        return account, limits


# 1. 输入：调用方传入的 limits。
# 2. 逻辑：将对象转换为可传输表示，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, int]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _serialize_limits(limits: BudgetLimits) -> dict[str, int]:
    return {dimension.value: limits.values[dimension] for dimension in BudgetDimension}


# 1. 输入：调用方传入的 parent_operation_id、dimension。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def budget_charge_operation_id(*, parent_operation_id: UUID, dimension: BudgetDimension) -> UUID:
    """Derive one stable idempotency key per charged dimension without request content."""
    return uuid5(NAMESPACE_URL, f"agent-budget:{parent_operation_id}:{dimension.value}")


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 BudgetLimits；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _deserialize_limits(value: dict[str, int] | None) -> BudgetLimits:
    if value is None:
        raise BudgetPolicyInvalid("budget account does not retain effective limits")
    try:
        return BudgetLimits(values={BudgetDimension(key): amount for key, amount in value.items()})
    except (TypeError, ValueError) as error:
        raise BudgetPolicyInvalid("budget account limits are invalid") from error


# 1. 输入：调用方传入的 account、limits、exhausted_dimension。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 BudgetSnapshotRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _snapshot(
    account: AgentBudgetAccount,
    limits: BudgetLimits,
    exhausted_dimension: BudgetDimension | None = None,
) -> BudgetSnapshotRef:
    used = {
        BudgetDimension.MODEL_CALLS: account.model_calls_used,
        BudgetDimension.INPUT_TOKENS: account.input_tokens_used,
        BudgetDimension.OUTPUT_TOKENS: account.output_tokens_used,
        BudgetDimension.TOOL_CALLS: account.tool_calls_used,
        BudgetDimension.GRAPH_NODES: account.graph_nodes_used,
        BudgetDimension.RETRIEVAL_ATTEMPTS: account.retrieval_attempts_used,
        BudgetDimension.DRAFT_REPAIRS: account.draft_repairs_used,
        BudgetDimension.WALL_TIME_MS: account.wall_time_ms_used,
        BudgetDimension.CONTEXT_TOKENS: account.context_tokens_used,
    }
    return snapshot_for_usage(
        account_id=account.budget_account_id,
        version=account.version,
        limits=limits,
        used=used,
        exhausted_dimension=exhausted_dimension,
    )
