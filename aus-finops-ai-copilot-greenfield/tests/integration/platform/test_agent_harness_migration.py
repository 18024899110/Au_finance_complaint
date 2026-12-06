import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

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
from apps.api.app.models.security import Tenant
from tests.support.paths import repository_root

MIGRATION = (
    repository_root(__file__)
    / "apps"
    / "api"
    / "alembic"
    / "versions"
    / "0027_agent_harness.py"
)
BUDGET_LIMITS_MIGRATION = (
    repository_root(__file__)
    / "apps"
    / "api"
    / "alembic"
    / "versions"
    / "0029_agent_budget_effective_limits.py"
)


def test_agent_harness_migration_defines_reference_only_ledger() -> None:
    source = MIGRATION.read_text(encoding="utf-8")

    for table_name in (
        "agent_plan_versions",
        "agent_budget_accounts",
        "agent_budget_events",
        "agent_context_manifests",
        "agent_context_manifest_entries",
        "agent_model_invocations",
        "agent_tool_invocations",
        "conversation_summaries",
        "case_fact_scans",
        "case_fact_scan_sources",
        "case_fact_current_manifests",
    ):
        assert f'"{table_name}"' in source

    for forbidden_column in (
        "raw_query",
        "rewritten_query",
        "prompt_text",
        "model_output",
        "tool_arguments",
        "tool_result",
        "source_text",
        "draft_text",
        "embedding_vector",
    ):
        assert forbidden_column not in source

    assert source.count("_append_only(table_name)") == 1
    assert "case_fact_scans_completed_immutable" in source


def test_agent_harness_migration_uses_the_current_greenfield_head() -> None:
    source = MIGRATION.read_text(encoding="utf-8")

    assert 'revision = "0027_agent_harness"' in source
    assert 'down_revision = "0026_official_validators"' in source


def test_budget_limit_migration_requires_explicit_new_account_limits() -> None:
    source = BUDGET_LIMITS_MIGRATION.read_text(encoding="utf-8")

    assert 'revision = "0029_agent_budget_limits"' in source
    assert 'down_revision = "0028_case_fact_scan_cas"' in source
    assert 'sa.Column("effective_limits", sa.JSON(), nullable=True)' in source
    assert "server_default" not in source


async def _seed_running_run(session: AsyncSession) -> tuple[UUID, UUID, UUID, UUID, UUID]:
    tenant = Tenant()
    other_tenant = Tenant()
    session.add_all([tenant, other_tenant])
    await session.flush()
    case = Case(tenant_id=tenant.tenant_id)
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
    return tenant.tenant_id, other_tenant.tenant_id, case.case_id, conversation.conversation_id, run.run_id


@pytest.mark.asyncio
async def test_postgres_agent_harness_ledger_constraints() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_async_engine(database_url)
    connection = await engine.connect()
    session = AsyncSession(bind=connection, expire_on_commit=False)
    try:
        tenant_id, other_tenant_id, case_id, conversation_id, run_id = await _seed_running_run(session)
        forbidden_column_count = await session.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema = 'public' "
                "AND table_name IN ('agent_plan_versions', 'agent_model_invocations', "
                "'agent_tool_invocations', 'agent_context_manifests') "
                "AND column_name IN ('raw_query', 'rewritten_query', 'prompt_text', "
                "'model_output', 'tool_arguments', 'tool_result', 'source_text', "
                "'draft_text', 'embedding_vector')"
            )
        )
        assert forbidden_column_count == 0
        effective_limit_column = await session.scalar(
            text(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'agent_budget_accounts' "
                "AND column_name = 'effective_limits'"
            )
        )
        assert effective_limit_column == "YES"
        append_only_trigger_count = await session.scalar(
            text(
                "SELECT count(*) FROM pg_trigger "
                "WHERE tgname IN ('agent_plan_versions_append_only', "
                "'agent_budget_events_append_only', 'agent_context_manifests_append_only', "
                "'agent_model_invocations_append_only', 'agent_tool_invocations_append_only', "
                "'conversation_summaries_append_only') AND NOT tgisinternal"
            )
        )
        assert append_only_trigger_count == 6
        with pytest.raises(IntegrityError, match="ck_agent_plans_validated"):
            async with session.begin_nested():
                await session.execute(
                    text(
                        "INSERT INTO agent_plan_versions "
                        "(plan_id, tenant_id, run_id, plan_version, turn_intents, ordered_steps, "
                        "step_count, graph_configuration_id, prompt_bundle_id, model_policy_id, "
                        "budget_policy_id, context_policy_id, tool_policy_id, capability_activation_id, "
                        "configuration_bundle_hash, validation_status, validation_hash) "
                        "VALUES (:plan_id, :tenant_id, :run_id, 1, CAST(:intents AS json), "
                        "CAST(:steps AS json), 1, :graph_id, :prompt_id, :model_id, :budget_id, "
                        ":context_id, :tool_id, :activation_id, :bundle_hash, 'proposed', :validation_hash)"
                    ),
                    {
                        "plan_id": uuid4(),
                        "tenant_id": tenant_id,
                        "run_id": run_id,
                        "intents": '["initial_analysis"]',
                        "steps": '[{"node":"case_facts","reason_code":"initial_fact_scan"}]',
                        "graph_id": uuid4(),
                        "prompt_id": uuid4(),
                        "model_id": uuid4(),
                        "budget_id": uuid4(),
                        "context_id": uuid4(),
                        "tool_id": uuid4(),
                        "activation_id": uuid4(),
                        "bundle_hash": "b" * 64,
                        "validation_hash": "c" * 64,
                    },
                )
        account_id = uuid4()
        await session.execute(
            text(
                "INSERT INTO agent_budget_accounts "
                "(budget_account_id, tenant_id, run_id, budget_policy_id, limits_hash) "
                "VALUES (:account_id, :tenant_id, :run_id, :policy_id, :limits_hash)"
            ),
            {
                "account_id": account_id,
                "tenant_id": tenant_id,
                "run_id": run_id,
                "policy_id": uuid4(),
                "limits_hash": "c" * 64,
            },
        )
        event_id = uuid4()
        operation_id = uuid4()
        event_values = {
            "event_id": event_id,
            "tenant_id": tenant_id,
            "account_id": account_id,
            "operation_id": operation_id,
            "agent_name": "case_facts",
            "node_id": "case_facts",
        }
        await session.execute(
            text(
                "INSERT INTO agent_budget_events "
                "(budget_event_id, tenant_id, budget_account_id, operation_id, dimension, amount, "
                "before_value, after_value, agent_name, node_id, accepted, exhausted) "
                "VALUES (:event_id, :tenant_id, :account_id, :operation_id, 'model_calls', 1, 0, 1, "
                ":agent_name, :node_id, true, false)"
            ),
            event_values,
        )
        with pytest.raises(IntegrityError, match="uq_agent_budget_events_operation"):
            async with session.begin_nested():
                await session.execute(
                    text(
                        "INSERT INTO agent_budget_events "
                        "(budget_event_id, tenant_id, budget_account_id, operation_id, dimension, amount, "
                        "before_value, after_value, agent_name, node_id, accepted, exhausted) "
                        "VALUES (:event_id, :tenant_id, :account_id, :operation_id, 'model_calls', 1, 1, 2, "
                        ":agent_name, :node_id, true, false)"
                    ),
                    {**event_values, "event_id": uuid4()},
                )
        with pytest.raises(IntegrityError, match="fk_agent_budget_events_tenant_account"):
            async with session.begin_nested():
                await session.execute(
                    text(
                        "INSERT INTO agent_budget_events "
                        "(budget_event_id, tenant_id, budget_account_id, operation_id, dimension, amount, "
                        "before_value, after_value, agent_name, node_id, accepted, exhausted) "
                        "VALUES (:event_id, :tenant_id, :account_id, :operation_id, 'model_calls', 1, 0, 1, "
                        ":agent_name, :node_id, true, false)"
                    ),
                    {
                        **event_values,
                        "event_id": uuid4(),
                        "operation_id": uuid4(),
                        "tenant_id": other_tenant_id,
                    },
                )
        with pytest.raises(DBAPIError, match="append-only"):
            async with session.begin_nested():
                await session.execute(
                    text("UPDATE agent_budget_events SET amount = 2 WHERE budget_event_id = :event_id"),
                    {"event_id": event_id},
                )

        summary_id = uuid4()
        await session.execute(
            text(
                "INSERT INTO conversation_summaries "
                "(summary_id, tenant_id, conversation_id, summary_version, first_message_id, "
                "last_message_id, first_sequence_no, last_sequence_no, source_message_manifest, "
                "structured_payload_ciphertext, natural_payload_ciphertext, content_key_ref, "
                "summary_schema_version, model_policy_id, prompt_bundle_id, summary_hash, status) "
                "VALUES (:summary_id, :tenant_id, :conversation_id, 1, :message_id, :message_id, "
                "1, 1, CAST(:manifest AS json), 'sealed-structured', 'sealed-natural', 'test-key', "
                "'v1', :model_policy_id, :prompt_bundle_id, :summary_hash, 'active')"
            ),
            {
                "summary_id": summary_id,
                "tenant_id": tenant_id,
                "conversation_id": conversation_id,
                "message_id": (
                    await session.scalar(
                        text(
                            "SELECT message_id FROM conversation_messages "
                            "WHERE conversation_id = :conversation_id"
                        ),
                        {"conversation_id": conversation_id},
                    )
                ),
                "manifest": "[]",
                "model_policy_id": uuid4(),
                "prompt_bundle_id": uuid4(),
                "summary_hash": "d" * 64,
            },
        )
        with pytest.raises(DBAPIError, match="append-only"):
            async with session.begin_nested():
                await session.execute(
                    text("UPDATE conversation_summaries SET status = 'superseded' WHERE summary_id = :summary_id"),
                    {"summary_id": summary_id},
                )

        source_id = uuid4()
        source_version_id = uuid4()
        await session.execute(
            text(
                "INSERT INTO evidence_sources "
                "(source_id, scope_kind, tenant_id, case_id, source_kind, source_role, "
                "lifecycle_status, created_by_type, version) "
                "VALUES (:source_id, 'tenant', :tenant_id, :case_id, 'case_attachment', "
                "'case_fact', 'active', 'system', 1)"
            ),
            {"source_id": source_id, "tenant_id": tenant_id, "case_id": case_id},
        )
        await session.execute(
            text(
                "INSERT INTO evidence_source_versions "
                "(source_version_id, source_id, scope_kind, tenant_id, version_number, "
                "processing_status) VALUES (:source_version_id, :source_id, 'tenant', "
                ":tenant_id, 1, 'ready')"
            ),
            {
                "source_version_id": source_version_id,
                "source_id": source_id,
                "tenant_id": tenant_id,
            },
        )
        await session.execute(
            text(
                "UPDATE evidence_sources SET current_source_version_id = :source_version_id "
                "WHERE source_id = :source_id"
            ),
            {"source_version_id": source_version_id, "source_id": source_id},
        )
        scan_id = uuid4()
        await session.execute(
            text(
                "INSERT INTO case_fact_scans "
                "(fact_scan_id, tenant_id, case_id, run_id, scan_mode, expected_case_version, "
                "source_manifest_hash, field_coverage, configuration_bundle_hash) "
                "VALUES (:scan_id, :tenant_id, :case_id, :run_id, 'full', 1, :manifest_hash, "
                "CAST(:coverage AS json), :configuration_hash)"
            ),
            {
                "scan_id": scan_id,
                "tenant_id": tenant_id,
                "case_id": case_id,
                "run_id": run_id,
                "manifest_hash": "e" * 64,
                "coverage": "[]",
                "configuration_hash": "f" * 64,
            },
        )
        with pytest.raises(DBAPIError, match="missing a current source"):
            async with session.begin_nested():
                await session.execute(
                    text(
                        "UPDATE case_fact_scans SET status = 'completed', completed_at = CURRENT_TIMESTAMP "
                        "WHERE fact_scan_id = :scan_id"
                    ),
                    {"scan_id": scan_id},
                )
    finally:
        await session.close()
        await connection.rollback()
        await connection.close()
        await engine.dispose()
