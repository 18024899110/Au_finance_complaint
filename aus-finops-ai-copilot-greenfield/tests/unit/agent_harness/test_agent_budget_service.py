from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.repositories.agent_harness_repository import HarnessConflictError
from apps.api.app.services.agent_budget_service import (
    AgentBudgetService,
    budget_charge_operation_id,
)
from packages.agent_harness.budgets import (
    BudgetCapacityUnavailable,
    BudgetPolicyInvalid,
    effective_budget_limits,
)
from packages.schemas.agent_types import AgentName
from packages.schemas.budget_types import BudgetChargeRequest, BudgetDimension, BudgetLimits
from tests.unit.agent_harness.test_harness_services import _run_and_context


def _limits(value: int, *, tool_calls: int | None = None) -> BudgetLimits:
    values = {dimension: value for dimension in BudgetDimension}
    if tool_calls is not None:
        values[BudgetDimension.TOOL_CALLS] = tool_calls
    return BudgetLimits(values=values)


@pytest.mark.asyncio
async def test_budget_account_uses_the_stricter_limits_and_replays_operations(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        service = AgentBudgetService(session)
        account = await service.create_account(
            context=context,
            platform_limits=_limits(2),
            tenant_limits=_limits(2, tool_calls=1),
        )
        assert account.remaining[BudgetDimension.TOOL_CALLS] == 1

        request = BudgetChargeRequest(
            operation_id=budget_charge_operation_id(
                parent_operation_id=context.operation_id,
                dimension=BudgetDimension.TOOL_CALLS,
            ),
            dimension=BudgetDimension.TOOL_CALLS,
            amount=1,
            agent=AgentName.CASE_QA,
            node_id="case_qa",
        )
        charged = await service.charge(context=context, request=request, expected_version=1)
        replay = await service.charge(context=context, request=request, expected_version=1)

        assert charged.accepted and not charged.duplicate_operation
        assert replay.accepted and replay.duplicate_operation
        assert replay.snapshot.remaining[BudgetDimension.TOOL_CALLS] == 0
        assert replay.snapshot.version == 2


@pytest.mark.asyncio
async def test_rejected_charge_keeps_counters_and_preflight_blocks(session: AsyncSession) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        service = AgentBudgetService(session)
        await service.create_account(
            context=context,
            platform_limits=_limits(2, tool_calls=1),
            tenant_limits=_limits(2, tool_calls=1),
        )
        first = BudgetChargeRequest(
            operation_id=budget_charge_operation_id(
                parent_operation_id=context.operation_id,
                dimension=BudgetDimension.TOOL_CALLS,
            ),
            dimension=BudgetDimension.TOOL_CALLS,
            amount=1,
            agent=AgentName.CASE_QA,
            node_id="case_qa",
        )
        await service.charge(context=context, request=first, expected_version=1)
        blocked_context = context.model_copy(update={"operation_id": uuid4()})
        with pytest.raises(BudgetCapacityUnavailable) as preflight:
            await service.check_capacity(
                context=blocked_context,
                dimension=BudgetDimension.TOOL_CALLS,
                required_amount=1,
            )
        assert preflight.value.snapshot.remaining[BudgetDimension.TOOL_CALLS] == 0

        rejected = await service.charge(
            context=blocked_context,
            request=first.model_copy(
                update={
                    "operation_id": budget_charge_operation_id(
                        parent_operation_id=blocked_context.operation_id,
                        dimension=BudgetDimension.TOOL_CALLS,
                    )
                }
            ),
            expected_version=2,
        )
        assert not rejected.accepted
        assert rejected.snapshot.remaining[BudgetDimension.TOOL_CALLS] == 0
        assert rejected.snapshot.version == 2


def test_budget_policy_rejects_implicit_or_unbounded_repair_limits() -> None:
    with pytest.raises(BudgetPolicyInvalid, match="positive"):
        effective_budget_limits(platform=_limits(0), tenant=_limits(1))
    invalid_draft_limit = {dimension: 1 for dimension in BudgetDimension}
    invalid_draft_limit[BudgetDimension.DRAFT_REPAIRS] = 3
    with pytest.raises(BudgetPolicyInvalid, match="Draft repair"):
        effective_budget_limits(
            platform=BudgetLimits(values=invalid_draft_limit), tenant=_limits(1)
        )


@pytest.mark.asyncio
async def test_budget_charge_cannot_spoof_the_trusted_agent_or_operation(session: AsyncSession) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        service = AgentBudgetService(session)
        await service.create_account(
            context=context, platform_limits=_limits(2), tenant_limits=_limits(2)
        )
        with pytest.raises(ValueError, match="trusted derived operation"):
            await service.charge(
                context=context,
                request=BudgetChargeRequest(
                    operation_id=uuid4(),
                    dimension=BudgetDimension.TOOL_CALLS,
                    amount=1,
                    agent=AgentName.CASE_QA,
                    node_id="case_qa",
                ),
                expected_version=1,
            )
        with pytest.raises(HarnessConflictError, match="different immutable"):
            await service.create_account(
                context=context,
                platform_limits=_limits(1),
                tenant_limits=_limits(1),
            )
