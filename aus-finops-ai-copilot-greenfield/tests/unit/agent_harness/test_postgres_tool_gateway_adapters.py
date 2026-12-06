from uuid import uuid4

import pytest
from sqlalchemy import select

from apps.api.app.models.agent_harness import AgentBudgetEvent, AgentToolInvocation
from apps.api.app.services.agent_budget_service import AgentBudgetService
from apps.worker.worker.agent.tool_gateway_adapters import build_plan05_tool_gateway
from packages.agent_harness.tool_gateway import ToolGatewayPolicy
from packages.schemas.agent_types import AgentName
from packages.schemas.budget_types import BudgetDimension, BudgetLimits
from packages.schemas.tool_types import AgentToolCall, AgentToolName
from tests.unit.agent_harness.test_harness_services import _run_and_context


def _limits(value: int) -> BudgetLimits:
    return BudgetLimits(values={dimension: value for dimension in BudgetDimension})


@pytest.mark.asyncio
async def test_postgres_gateway_charges_each_tool_call_and_audits_disabled_plan06_ports(session) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        await AgentBudgetService(session).create_account(
            context=context,
            platform_limits=_limits(2),
            tenant_limits=_limits(2),
        )
        gateway = build_plan05_tool_gateway(
            session=session,
            policy=ToolGatewayPolicy(tool_configuration_id=uuid4(), timeout_ms=100),
        )
        result = await gateway.invoke(
            context=context,
            call=AgentToolCall(
                call_id=uuid4(), tool_name=AgentToolName.READ_DRAFT_DIFF, arguments={}
            ),
        )

        assert result.status == "capability_not_active"
        assert result.result_refs == ()
        events = list(await session.scalars(select(AgentBudgetEvent)))
        assert len(events) == 1
        assert events[0].dimension == BudgetDimension.TOOL_CALLS.value
        audit_rows = list(
            await session.scalars(select(AgentToolInvocation).order_by(AgentToolInvocation.phase))
        )
        assert [(row.phase, row.status) for row in audit_rows] == [
            ("finished", "capability_not_active"),
            ("started", "started"),
        ]


@pytest.mark.asyncio
async def test_gateway_replay_uses_the_same_stable_operation_budget_key(session) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        await AgentBudgetService(session).create_account(
            context=context,
            platform_limits=_limits(2),
            tenant_limits=_limits(2),
        )
        gateway = build_plan05_tool_gateway(
            session=session,
            policy=ToolGatewayPolicy(tool_configuration_id=uuid4(), timeout_ms=100),
        )
        call = AgentToolCall(
            call_id=uuid4(), tool_name=AgentToolName.READ_DRAFT_DIFF, arguments={}
        )
        first = await gateway.invoke(context=context, call=call)
        replay = await gateway.invoke(context=context, call=call)

        assert replay == first
        assert len(list(await session.scalars(select(AgentBudgetEvent)))) == 1
        assert len(list(await session.scalars(select(AgentToolInvocation)))) == 2
