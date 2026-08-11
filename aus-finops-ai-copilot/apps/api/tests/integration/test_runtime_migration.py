from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests._support import require_safe_test_database_url, reset_test_schema

pytestmark = [pytest.mark.integration, pytest.mark.postgres]

API_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_REVISION = "0006"


def _database_url() -> str:
    raw_url = os.environ.get("TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")
    return require_safe_test_database_url(raw_url)


def _run_alembic(*arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["DATABASE_URL"] = _database_url()
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", *arguments],
        cwd=API_ROOT,
        env=environment,
        check=check,
        capture_output=True,
        text=True,
    )


async def _execute(sql: str, **parameters: object) -> list[dict[str, object]]:
    engine: AsyncEngine = create_async_engine(_database_url())
    try:
        async with engine.begin() as connection:
            result = await connection.execute(text(sql), parameters)
            if not result.returns_rows:
                return []
            return [dict(row) for row in result.mappings().all()]
    finally:
        await engine.dispose()


@pytest.fixture
def postgres_migrated_to_0006() -> None:
    asyncio.run(reset_test_schema(_database_url()))
    _run_alembic("upgrade", RUNTIME_REVISION)
    yield
    _run_alembic("downgrade", "base", check=False)


async def _new_conversation() -> tuple[UUID, UUID, UUID, UUID]:
    tenant_id, case_id, conversation_id, user_id = uuid4(), uuid4(), uuid4(), uuid4()
    await _execute(
        """
        INSERT INTO users (user_id, email, full_name, is_active)
        VALUES (:user_id, :email, 'Runtime migration user', true)
        """,
        user_id=user_id,
        email=f"runtime-migration-{user_id}@example.test",
    )
    await _execute(
        "INSERT INTO tenants (tenant_id, name) VALUES (:tenant_id, :name)",
        tenant_id=tenant_id,
        name=f"runtime-migration-{tenant_id}",
    )
    await _execute(
        """
        INSERT INTO cases
        (case_id, tenant_id, complaint_text, complaint_channel, product_area, created_by)
        VALUES (:case_id, :tenant_id, 'migration fixture', 'email', 'other', :created_by)
        """,
        case_id=case_id,
        tenant_id=tenant_id,
        created_by=user_id,
    )
    await _execute(
        """
        INSERT INTO conversations (conversation_id, tenant_id, case_id, status)
        VALUES (:conversation_id, :tenant_id, :case_id, 'active')
        """,
        conversation_id=conversation_id,
        tenant_id=tenant_id,
        case_id=case_id,
    )
    return tenant_id, case_id, conversation_id, user_id


async def _insert_message(*, tenant_id: UUID, conversation_id: UUID) -> UUID:
    message_id = uuid4()
    await _execute(
        """
        INSERT INTO conversation_messages
        (message_id, tenant_id, conversation_id, role, message_type, content_ciphertext,
         content_nonce, content_key_version, content_fingerprint, created_by, sequence_no)
        VALUES (:message_id, :tenant_id, :conversation_id, 'user', 'user_request', :ciphertext,
                :nonce, 'test-key-v1', :fingerprint, :created_by, 1)
        """,
        message_id=message_id,
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        ciphertext=b"ciphertext",
        nonce=b"nonce",
        fingerprint="a" * 64,
        created_by=uuid4(),
    )
    return message_id


async def _insert_turn(*, tenant_id: UUID, conversation_id: UUID, user_message_id: UUID) -> UUID:
    turn_id = uuid4()
    await _execute(
        """
        INSERT INTO conversation_turns
        (turn_id, tenant_id, conversation_id, user_message_id, turn_type, status, client_request_id)
        VALUES (:turn_id, :tenant_id, :conversation_id, :user_message_id,
                'case_question', 'accepted', :client_request_id)
        """,
        turn_id=turn_id,
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        user_message_id=user_message_id,
        client_request_id=uuid4(),
    )
    return turn_id


async def _insert_run(
    *,
    tenant_id: UUID,
    case_id: UUID,
    conversation_id: UUID,
    turn_id: UUID,
    user_id: UUID,
    attempt_no: int = 1,
) -> UUID:
    run_id = uuid4()
    await _execute(
        """
        INSERT INTO agent_runs
        (run_id, tenant_id, case_id, conversation_id, turn_id, attempt_no, client_request_id,
         status, turn_type, checkpoint_thread_id, triggered_by_user_id, actor_roles_snapshot)
        VALUES (:run_id, :tenant_id, :case_id, :conversation_id, :turn_id, :attempt_no,
                :client_request_id, 'queued', 'case_question', :checkpoint_thread_id,
                :triggered_by_user_id, '[]'::jsonb)
        """,
        run_id=run_id,
        tenant_id=tenant_id,
        case_id=case_id,
        conversation_id=conversation_id,
        turn_id=turn_id,
        attempt_no=attempt_no,
        client_request_id=uuid4(),
        checkpoint_thread_id=str(run_id),
        triggered_by_user_id=user_id,
    )
    return run_id


def test_only_one_active_turn_per_conversation(postgres_migrated_to_0006: None) -> None:
    tenant_id, _, conversation_id, _ = asyncio.run(_new_conversation())
    user_message_id = asyncio.run(
        _insert_message(tenant_id=tenant_id, conversation_id=conversation_id)
    )
    asyncio.run(
        _insert_turn(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            user_message_id=user_message_id,
        )
    )

    with pytest.raises(Exception, match="uq_conversation_turns_active"):
        asyncio.run(
            _insert_turn(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                user_message_id=user_message_id,
            )
        )


def test_different_conversations_can_have_active_turns(postgres_migrated_to_0006: None) -> None:
    first_tenant_id, _, first_conversation_id, _ = asyncio.run(_new_conversation())
    second_tenant_id, _, second_conversation_id, _ = asyncio.run(_new_conversation())
    first_message_id = asyncio.run(
        _insert_message(tenant_id=first_tenant_id, conversation_id=first_conversation_id)
    )
    second_message_id = asyncio.run(
        _insert_message(tenant_id=second_tenant_id, conversation_id=second_conversation_id)
    )

    asyncio.run(
        _insert_turn(
            tenant_id=first_tenant_id,
            conversation_id=first_conversation_id,
            user_message_id=first_message_id,
        )
    )
    asyncio.run(
        _insert_turn(
            tenant_id=second_tenant_id,
            conversation_id=second_conversation_id,
            user_message_id=second_message_id,
        )
    )


def test_runtime_records_are_append_only_and_event_cursor_is_global(
    postgres_migrated_to_0006: None,
) -> None:
    tenant_id, case_id, conversation_id, user_id = asyncio.run(_new_conversation())
    message_id = asyncio.run(_insert_message(tenant_id=tenant_id, conversation_id=conversation_id))
    turn_id = asyncio.run(
        _insert_turn(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            user_message_id=message_id,
        )
    )
    run_id = asyncio.run(
        _insert_run(
            tenant_id=tenant_id,
            case_id=case_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            user_id=user_id,
        )
    )
    event_ids = asyncio.run(
        _execute(
            """
            INSERT INTO run_events
            (tenant_id, case_id, conversation_id, turn_id, run_id, event_key, event_type,
             schema_version, visibility, payload)
            VALUES
            (:tenant_id, :case_id, :conversation_id, :turn_id, :run_id, 'first', 'run_queued',
             'v1', 'case_handler', '{}'::jsonb),
            (:tenant_id, :case_id, :conversation_id, :turn_id, :run_id, 'second', 'run_started',
             'v1', 'case_handler', '{}'::jsonb)
            RETURNING event_id
            """,
            tenant_id=tenant_id,
            case_id=case_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            run_id=run_id,
        )
    )
    assert event_ids[0]["event_id"] < event_ids[1]["event_id"]

    with pytest.raises(Exception, match="conversation_messages is immutable"):
        asyncio.run(
            _execute(
                "UPDATE conversation_messages SET sequence_no = 2 WHERE message_id = :message_id",
                message_id=message_id,
            )
        )
    with pytest.raises(Exception, match="run_events is immutable"):
        asyncio.run(
            _execute("DELETE FROM run_events WHERE run_id = :run_id", run_id=run_id)
        )
    summary_id = uuid4()
    asyncio.run(
        _execute(
            """
            INSERT INTO conversation_summaries
            (summary_id, tenant_id, conversation_id, from_sequence_no, to_sequence_no, schema_version,
             structured_ciphertext, structured_nonce, structured_key_version, natural_ciphertext,
             natural_nonce, natural_key_version, source_message_fingerprints, created_by_run_id)
            VALUES (:summary_id, :tenant_id, :conversation_id, 1, 1, 'v1', :ciphertext, :nonce,
                    'test-key-v1', :ciphertext, :nonce, 'test-key-v1', '["fingerprint"]'::jsonb, :run_id)
            """,
            summary_id=summary_id,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            ciphertext=b"summary",
            nonce=b"nonce",
            run_id=run_id,
        )
    )
    with pytest.raises(Exception, match="conversation_summaries is immutable"):
        asyncio.run(
            _execute(
                "UPDATE conversation_summaries SET schema_version = 'v2' WHERE summary_id = :summary_id",
                summary_id=summary_id,
            )
        )


def test_runtime_constraints_and_guarded_downgrade(postgres_migrated_to_0006: None) -> None:
    tenant_id, case_id, conversation_id, user_id = asyncio.run(_new_conversation())
    message_id = asyncio.run(_insert_message(tenant_id=tenant_id, conversation_id=conversation_id))
    turn_id = asyncio.run(
        _insert_turn(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            user_message_id=message_id,
        )
    )
    run_id = asyncio.run(
        _insert_run(
            tenant_id=tenant_id,
            case_id=case_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            user_id=user_id,
        )
    )

    with pytest.raises(Exception, match="ck_agent_runs_checkpoint_thread"):
        asyncio.run(
            _execute(
                """
                INSERT INTO agent_runs
                (run_id, tenant_id, case_id, conversation_id, turn_id, attempt_no, client_request_id,
                 status, turn_type, checkpoint_thread_id, triggered_by_user_id, actor_roles_snapshot)
                VALUES (:run_id, :tenant_id, :case_id, :conversation_id, :turn_id, 2,
                        :client_request_id, 'queued', 'case_question', 'not-the-run-id',
                        :triggered_by_user_id, '[]'::jsonb)
                """,
                run_id=uuid4(),
                tenant_id=tenant_id,
                case_id=case_id,
                conversation_id=conversation_id,
                turn_id=turn_id,
                client_request_id=uuid4(),
                triggered_by_user_id=user_id,
            )
        )

    asyncio.run(
        _execute(
            """
            INSERT INTO run_operations
            (tenant_id, run_id, node_id, operation_key, status, result_type, result_id, result_version)
            VALUES (:tenant_id, :run_id, 'facts', 'create-evidence', 'completed', 'evidence', :result_id, 1)
            """,
            tenant_id=tenant_id,
            run_id=run_id,
            result_id=uuid4(),
        )
    )
    with pytest.raises(Exception, match="run_operations is immutable after completion"):
        asyncio.run(
            _execute(
                "UPDATE run_operations SET result_version = 2 WHERE run_id = :run_id",
                run_id=run_id,
            )
        )

    with pytest.raises(Exception, match="uq_conversation_messages_sequence"):
        asyncio.run(
            _execute(
                """
                INSERT INTO conversation_messages
                (message_id, tenant_id, conversation_id, role, message_type, content_ciphertext,
                 content_nonce, content_key_version, content_fingerprint, created_by, sequence_no)
                VALUES (:message_id, :tenant_id, :conversation_id, 'user', 'user_request', :ciphertext,
                        :nonce, 'test-key-v1', :fingerprint, :created_by, 1)
                """,
                message_id=uuid4(),
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                ciphertext=b"ciphertext",
                nonce=b"nonce",
                fingerprint="b" * 64,
                created_by=user_id,
            )
    )

    outbox_idempotency_key = f"agent-run:{run_id}"
    asyncio.run(
        _execute(
            """
            INSERT INTO outbox_events
            (tenant_id, aggregate_type, aggregate_id, event_type, reference_type,
             reference_id, routing_key, idempotency_key)
            VALUES (:tenant_id, 'agent_run', :run_id, 'agent.run.requested', 'agent_run',
                    :run_id, 'agent_interactive', :idempotency_key)
            """,
            tenant_id=tenant_id,
            run_id=run_id,
            idempotency_key=outbox_idempotency_key,
        )
    )
    with pytest.raises(Exception, match="idempotency_key"):
        asyncio.run(
            _execute(
                """
                INSERT INTO outbox_events
                (tenant_id, aggregate_type, aggregate_id, event_type, reference_type,
                 reference_id, routing_key, idempotency_key)
                VALUES (:tenant_id, 'agent_run', :run_id, 'agent.run.requested', 'agent_run',
                        :run_id, 'agent_interactive', :idempotency_key)
                """,
                tenant_id=tenant_id,
                run_id=run_id,
                idempotency_key=outbox_idempotency_key,
            )
        )

    _run_alembic("upgrade", RUNTIME_REVISION)
    migration_runs = asyncio.run(
        _execute(
            """
            SELECT input_count, output_count, checksum
            FROM migration_runs
            WHERE revision = :revision AND batch_key = 'conversation_reliable_runtime_schema'
            """,
            revision=RUNTIME_REVISION,
        )
    )
    assert len(migration_runs) == 1
    assert migration_runs[0]["input_count"] == migration_runs[0]["output_count"] == 0
    assert migration_runs[0]["checksum"]
    result = _run_alembic("downgrade", "0005", check=False)
    assert result.returncode != 0
    assert "refuse downgrade" in (result.stdout + result.stderr).lower()
