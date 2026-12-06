import os
from datetime import datetime
from importlib import import_module
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from apps.api.app.models.search_collection import SearchCollectionVersion
from apps.api.app.repositories.search_collection_repository import SearchCollectionRepository
from packages.schemas.search_index_types import SearchCollectionFamily


def test_policy_retrieval_migration_follows_the_current_greenfield_head() -> None:
    migration = import_module("apps.api.alembic.versions.0021_merge_policy_retrieval_heads")

    assert migration.revision == "0021_policy_retrieval_merge"
    assert migration.down_revision == (
        "0020_policy_lifecycle",
        "0016_official_source_entrypoint",
    )


@pytest.mark.asyncio
async def test_postgres_policy_retrieval_schema_rejects_invalid_alias_approval() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL migration integration tests")
    engine = create_async_engine(database_url)
    version_id, actor_id = uuid4(), uuid4()
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                columns = set(
                    (
                        await connection.scalars(
                            text(
                                "SELECT column_name FROM information_schema.columns "
                                "WHERE table_name IN ('retrieval_bundles', 'retrieval_attempts', "
                                "'retrieval_candidates', 'retrieval_selections')"
                            )
                        )
                    ).all()
                )
                assert "query_text" not in columns
                assert "canonical_text" not in columns
                await connection.execute(
                    text(
                        "INSERT INTO search_collection_versions (collection_version_id, family, "
                        "physical_collection, schema_version, embedding_config_version, "
                        "retrieval_config_version, build_status, reconciliation_status, health_status, "
                        "version) VALUES (:id, 'tenant_policy_chunks', 'tenant_policy_chunks_test_v1', "
                        "'schema-v1', 'embedding-v1', 'retrieval-v1', 'ready', 'complete', 'healthy', 1)"
                    ),
                    {"id": version_id},
                )
                with pytest.raises(DBAPIError):
                    async with connection.begin_nested():
                        await connection.execute(
                            text(
                                "INSERT INTO search_alias_activations (activation_id, family, "
                                "candidate_collection_version_id, first_approver_user_id, "
                                "second_approver_user_id, first_approval_ref, hard_gate_snapshot_hash, "
                                "status, version) VALUES (:id, 'tenant_policy_chunks', :version_id, "
                                ":actor_id, :actor_id, :approval_id, :hash, 'approved', 1)"
                            ),
                            {
                                "id": uuid4(),
                                "version_id": version_id,
                                "actor_id": actor_id,
                                "approval_id": uuid4(),
                                "hash": "a" * 64,
                            },
                        )
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_collection_family_state_initializes_all_stable_aliases() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL migration integration tests")
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    text(
                        "SELECT family, current_collection_version_id, version "
                        "FROM search_collection_family_states ORDER BY family"
                    )
                )
            ).all()
    finally:
        await engine.dispose()

    assert rows == [
        ("case_attachment_chunks", None, 1),
        ("official_policy_chunks", None, 1),
        ("tenant_experience_chunks", None, 1),
        ("tenant_policy_chunks", None, 1),
    ]


@pytest.mark.asyncio
async def test_postgres_alias_activation_compares_and_swaps_the_family_pointer() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL migration integration tests")
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                async with AsyncSession(bind=connection, expire_on_commit=False) as session:
                    candidate = SearchCollectionVersion(
                        family=SearchCollectionFamily.TENANT_POLICY_CHUNKS.value,
                        physical_collection=f"tenant_policy_chunks_test_{uuid4().hex}",
                        schema_version="schema-v1",
                        embedding_config_version="embedding-v1",
                        retrieval_config_version="retrieval-v1",
                        build_status="ready",
                        reconciliation_status="complete",
                        gold_set_report_ref="gold-v1",
                        security_report_ref="security-v1",
                        capacity_report_ref="capacity-v1",
                        health_status="healthy",
                        version=1,
                    )
                    session.add(candidate)
                    await session.flush()
                    repository = SearchCollectionRepository(session)
                    activation = await repository.propose_activation(
                        family=SearchCollectionFamily.TENANT_POLICY_CHUNKS,
                        candidate_collection_version_id=candidate.collection_version_id,
                        first_approver_user_id=uuid4(),
                        first_approval_ref=uuid4(),
                        hard_gate_snapshot_hash="a" * 64,
                    )
                    approved = await repository.approve_second(
                        activation_id=activation.activation_id,
                        second_approver_user_id=uuid4(),
                        second_approval_ref=uuid4(),
                        expected_version=activation.version,
                    )
                    assert approved is not None
                    state = await repository.execute_activation(
                        activation_id=activation.activation_id,
                        expected_version=approved.version,
                        executed_by="svc_milvus_collection_admin",
                        execution_receipt={"strong_readback": "passed"},
                        now=datetime.now().astimezone(),
                    )
                    assert state is not None
                    assert state.current_version_id == candidate.collection_version_id
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()
