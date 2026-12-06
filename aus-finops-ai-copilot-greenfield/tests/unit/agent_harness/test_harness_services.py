from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import (
    AgentBudgetAccount,
    AgentBudgetEvent,
    AgentModelInvocation,
    CaseFactCurrentManifest,
    ConversationSummary,
)
from apps.api.app.models.conversation import (
    AgentRun,
    AgentRunStatus,
    Case,
    Conversation,
    ConversationMessage,
    ConversationTurn,
    MessageRole,
    TurnStatus,
)
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.security import Tenant
from apps.api.app.repositories.agent_harness_repository import (
    AgentHarnessRepository,
    HarnessConflictError,
    HarnessScopeError,
)
from apps.api.app.repositories.conversation_summary_repository import ConversationSummaryRepository
from apps.api.app.services.agent_invocation_audit_service import (
    AgentInvocationAuditService,
    ModelInvocationFinish,
    ModelInvocationStart,
)
from apps.api.app.services.agent_plan_service import AgentPlanService
from apps.api.app.services.case_fact_scan_service import CaseFactScanService
from packages.schemas.agent_output_types import FactsCoverageResult, SupervisorPlanProposal
from packages.schemas.agent_types import (
    AgentName,
    AgentNodeId,
    AgentRuntimeConfigurationRef,
    PlanReasonCode,
    TrustedRunContext,
    TurnIntent,
)
from packages.schemas.budget_types import BudgetDimension


async def _run_and_context(
    session: AsyncSession, *, agent: AgentName
) -> tuple[TrustedRunContext, UUID]:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    case = Case(tenant_id=tenant.tenant_id, version=1)
    session.add(case)
    await session.flush()
    conversation = Conversation(tenant_id=tenant.tenant_id, case_id=case.case_id)
    session.add(conversation)
    await session.flush()
    message = ConversationMessage.from_protected_content(
        conversation_id=conversation.conversation_id,
        turn_id=None,
        role=MessageRole.USER,
        content_ciphertext="sealed",
        content_key_ref="test-key",
        content_hash="a" * 64,
        message_type="user_request",
        created_by=None,
        sequence_no=1,
    )
    session.add(message)
    await session.flush()
    turn = ConversationTurn(
        conversation_id=conversation.conversation_id,
        user_message_id=message.message_id,
        turn_type="initial_analysis",
        status=TurnStatus.RUNNING,
        idempotency_key=str(uuid4()),
        request_hash="b" * 64,
    )
    session.add(turn)
    await session.flush()
    run = AgentRun(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        conversation_id=conversation.conversation_id,
        turn_id=turn.turn_id,
        attempt_no=1,
        status=AgentRunStatus.RUNNING,
        checkpoint_thread_id=str(uuid4()),
    )
    session.add(run)
    await session.flush()
    return (
        TrustedRunContext(
            tenant_id=tenant.tenant_id,
            case_id=case.case_id,
            conversation_id=conversation.conversation_id,
            turn_id=turn.turn_id,
            run_id=run.run_id,
            triggering_actor_id=uuid4(),
            agent=agent,
            node_id=AgentNodeId(agent.value),
            operation_id=uuid4(),
            runtime_configuration=AgentRuntimeConfigurationRef(
                graph_configuration_id=uuid4(),
                prompt_bundle_id=uuid4(),
                model_policy_id=uuid4(),
                budget_policy_id=uuid4(),
                context_policy_id=uuid4(),
                tool_policy_id=uuid4(),
                capability_activation_id=uuid4(),
                bundle_hash="c" * 64,
            ),
        ),
        tenant.tenant_id,
    )


def _proposal() -> SupervisorPlanProposal:
    return SupervisorPlanProposal(
        turn_intents=(TurnIntent.CASE_QUESTION,),
        proposed_nodes=(AgentNodeId.CASE_QA,),
        reason_codes=(PlanReasonCode.QUESTION_PRESENT,),
        requires_human_review=False,
    )


@pytest.mark.asyncio
async def test_plan_persistence_is_tenant_scoped_and_versioned(session: AsyncSession) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.SUPERVISOR)
        service = AgentPlanService(session)
        first = await service.persist_validated(
            context=context, proposal=_proposal(), parent_plan_id=None
        )
        second = await service.persist_validated(
            context=context, proposal=_proposal(), parent_plan_id=first.plan_id
        )
        assert (first.plan_version, second.plan_version) == (1, 2)

    async with session.begin():
        wrong_tenant = context.model_copy(update={"tenant_id": uuid4()})
        with pytest.raises(HarnessScopeError, match="trusted tenant"):
            await AgentPlanService(session).persist_validated(
                context=wrong_tenant, proposal=_proposal(), parent_plan_id=None
            )


@pytest.mark.asyncio
async def test_model_call_is_a_two_event_append_only_audit(session: AsyncSession) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        start = ModelInvocationStart(
            call_id=uuid4(),
            operation_id=uuid4(),
            model_policy_id=context.runtime_configuration.model_policy_id,
            primary_model_configuration_id=uuid4(),
            fallback_model_configuration_id=None,
            prompt_bundle_id=context.runtime_configuration.prompt_bundle_id,
            context_manifest_id=uuid4(),
            output_schema_name="case_qa_output",
            output_schema_version="1",
            input_fingerprint="d" * 64,
        )
        service = AgentInvocationAuditService(session)
        invocation = await service.start_model_call(context=context, request=start)
        finished = await service.finish_model_call(
            invocation=invocation,
            result=ModelInvocationFinish(
                status="completed",
                actual_provider_id="approved-provider",
                actual_deployment_id="approved-deployment",
                input_tokens=10,
                output_tokens=20,
                used_fallback=False,
                corrected_schema_once=False,
                output_fingerprint="e" * 64,
            ),
        )
        assert finished.status == "completed"
        rows = list(
            await session.scalars(
                select(AgentModelInvocation)
                .where(AgentModelInvocation.invocation_id == invocation.invocation_id)
                .order_by(AgentModelInvocation.phase)
            )
        )
        assert [(row.phase, row.status) for row in rows] == [
            ("finished", "completed"),
            ("started", "started"),
        ]


@pytest.mark.asyncio
async def test_budget_charge_uses_operation_idempotency_and_version_cas(session: AsyncSession) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        account = AgentBudgetAccount(
            tenant_id=context.tenant_id,
            run_id=context.run_id,
            budget_policy_id=context.runtime_configuration.budget_policy_id,
            limits_hash="f" * 64,
            version=1,
        )
        session.add(account)
        await session.flush()
        repository = AgentHarnessRepository(session)
        operation_id = uuid4()
        first = await repository.charge_budget(
            tenant_id=context.tenant_id,
            account_id=account.budget_account_id,
            expected_version=1,
            operation_id=operation_id,
            dimension=BudgetDimension.TOOL_CALLS,
            amount=1,
            limit=2,
            agent_name=context.agent.value,
            node_id=context.node_id.value,
        )
        replay = await repository.charge_budget(
            tenant_id=context.tenant_id,
            account_id=account.budget_account_id,
            expected_version=1,
            operation_id=operation_id,
            dimension=BudgetDimension.TOOL_CALLS,
            amount=1,
            limit=2,
            agent_name=context.agent.value,
            node_id=context.node_id.value,
        )
        assert first == replay
        assert len(list(await session.scalars(select(AgentBudgetEvent)))) == 1
        with pytest.raises(HarnessConflictError, match="CAS"):
            await repository.charge_budget(
                tenant_id=context.tenant_id,
                account_id=account.budget_account_id,
                expected_version=1,
                operation_id=uuid4(),
                dimension=BudgetDimension.TOOL_CALLS,
                amount=1,
                limit=2,
                agent_name=context.agent.value,
                node_id=context.node_id.value,
            )


async def _add_current_source(session: AsyncSession, context: TrustedRunContext) -> UUID:
    version_id = uuid4()
    source = EvidenceSource(
        tenant_id=context.tenant_id,
        case_id=context.case_id,
        source_kind="attachment",
        source_role="case_attachment",
        current_source_version_id=version_id,
        lifecycle_status="active",
        created_by_type="system",
    )
    session.add(source)
    await session.flush()
    session.add(
        EvidenceSourceVersion(
            source_version_id=version_id,
            source_id=source.source_id,
            tenant_id=context.tenant_id,
            version_number=1,
            page_count=1,
            processing_status="ready",
        )
    )
    await session.flush()
    return version_id


@pytest.mark.asyncio
async def test_full_fact_scan_requires_current_manifest_and_version_cas(session: AsyncSession) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_FACTS)
        source_version_id = await _add_current_source(session, context)
        service = CaseFactScanService(session)
        opened = await service.open_scan(context=context, mode="full", expected_case_version=1)
        completed = await service.complete_scan(
            context=context,
            scan_id=opened.scan_id,
            expected_version=1,
            coverage=FactsCoverageResult(
                scan_id=opened.scan_id,
                mode="full",
                source_manifest_hash=opened.source_manifest_hash,
                all_case_fields_scanned=True,
                scanned_source_version_ids=(source_version_id,),
                missing_source_version_ids=(),
                gap_codes=(),
            ),
        )
        assert completed.status == "completed"
        assert completed.version == 2
        assert await session.scalar(select(CaseFactCurrentManifest.fact_scan_id)) == opened.scan_id
        with pytest.raises(HarnessConflictError, match="CAS"):
            await service.complete_scan(
                context=context,
                scan_id=opened.scan_id,
                expected_version=1,
                coverage=FactsCoverageResult(
                    scan_id=opened.scan_id,
                    mode="full",
                    source_manifest_hash=opened.source_manifest_hash,
                    all_case_fields_scanned=True,
                    scanned_source_version_ids=(source_version_id,),
                    missing_source_version_ids=(),
                    gap_codes=(),
                ),
            )


@pytest.mark.asyncio
async def test_summary_repository_rejects_overlapping_source_ranges(session: AsyncSession) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        first_message_id = await session.scalar(
            select(ConversationMessage.message_id).where(
                ConversationMessage.conversation_id == context.conversation_id,
                ConversationMessage.sequence_no == 1,
            )
        )
        assert first_message_id is not None
        second = ConversationMessage.from_protected_content(
            conversation_id=context.conversation_id,
            turn_id=context.turn_id,
            role=MessageRole.ASSISTANT,
            content_ciphertext="sealed-second",
            content_key_ref="test-key",
            content_hash="f" * 64,
            message_type="assistant_response",
            created_by=None,
            sequence_no=2,
        )
        session.add(second)
        await session.flush()
        repository = ConversationSummaryRepository(session)
        summary = ConversationSummary(
            tenant_id=context.tenant_id,
            conversation_id=context.conversation_id,
            summary_version=1,
            first_message_id=first_message_id,
            last_message_id=second.message_id,
            first_sequence_no=1,
            last_sequence_no=2,
            source_message_manifest=[],
            structured_payload_ciphertext="sealed-structured",
            natural_payload_ciphertext="sealed-natural",
            content_key_ref="test-key",
            summary_schema_version="1",
            model_policy_id=context.runtime_configuration.model_policy_id,
            prompt_bundle_id=context.runtime_configuration.prompt_bundle_id,
            summary_hash="a" * 64,
            status="active",
        )
        await repository.append(summary)
        collision = ConversationSummary(
            tenant_id=context.tenant_id,
            conversation_id=context.conversation_id,
            summary_version=2,
            first_message_id=second.message_id,
            last_message_id=second.message_id,
            first_sequence_no=2,
            last_sequence_no=2,
            source_message_manifest=[],
            structured_payload_ciphertext="sealed-structured-2",
            natural_payload_ciphertext="sealed-natural-2",
            content_key_ref="test-key",
            summary_schema_version="1",
            model_policy_id=context.runtime_configuration.model_policy_id,
            prompt_bundle_id=context.runtime_configuration.prompt_bundle_id,
            summary_hash="b" * 64,
            status="active",
        )
        with pytest.raises(ValueError, match="overlaps"):
            await repository.append(collision)


@pytest.mark.asyncio
async def test_full_fact_scan_blocks_source_change_during_scan(session: AsyncSession) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_FACTS)
        source_version_id = await _add_current_source(session, context)
        service = CaseFactScanService(session)
        opened = await service.open_scan(context=context, mode="full", expected_case_version=1)
        source = await session.scalar(select(EvidenceSource).where(EvidenceSource.case_id == context.case_id))
        assert source is not None
        source.current_source_version_id = uuid4()
        with pytest.raises(HarnessConflictError, match="sources changed"):
            await service.complete_scan(
                context=context,
                scan_id=opened.scan_id,
                expected_version=1,
                coverage=FactsCoverageResult(
                    scan_id=opened.scan_id,
                    mode="full",
                    source_manifest_hash=opened.source_manifest_hash,
                    all_case_fields_scanned=True,
                    scanned_source_version_ids=(source_version_id,),
                    missing_source_version_ids=(),
                    gap_codes=(),
                ),
            )
