import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.models.conversation import OutboxEvent, OutboxStatus
from apps.api.app.models.security import Tenant
from apps.api.app.repositories.outbox_dispatch_repository import PostgresOutboxDispatchPort

NOW = datetime(2026, 8, 16, tzinfo=UTC)


def _tenant_ids() -> tuple[UUID, UUID]:
    first, second = sorted((uuid4(), uuid4()), key=str)
    return first, second


async def _seed_event(
    session_factory: async_sessionmaker,
    *,
    tenant_id: UUID,
    reference_id: UUID,
    available_at: datetime = NOW,
) -> UUID:
    async with session_factory() as session, session.begin():
        if await session.get(Tenant, tenant_id) is None:
            session.add(Tenant(tenant_id=tenant_id))
            await session.flush()
        event = OutboxEvent(
            tenant_id=tenant_id,
            event_type="agent.run.requested",
            reference_type="agent_run",
            reference_id=reference_id,
            routing_key="agent_interactive",
            idempotency_key=f"outbox-test:{uuid4()}",
            available_at=available_at,
        )
        session.add(event)
        await session.flush()
        return event.outbox_event_id


async def _reset_outbox(session_factory: async_sessionmaker) -> None:
    """The dedicated integration database retains no Outbox history between test cases."""
    async with session_factory() as session, session.begin():
        await session.execute(delete(OutboxEvent))


@pytest.mark.asyncio
async def test_postgres_outbox_leases_tenants_fairly_and_excludes_active_leases() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        await _reset_outbox(factory)
        first_tenant, second_tenant = _tenant_ids()
        first_reference = uuid4()
        second_reference = uuid4()
        third_reference = uuid4()
        await _seed_event(factory, tenant_id=first_tenant, reference_id=first_reference)
        await _seed_event(factory, tenant_id=first_tenant, reference_id=third_reference)
        await _seed_event(factory, tenant_id=second_tenant, reference_id=second_reference)
        port_a = PostgresOutboxDispatchPort(factory)
        port_b = PostgresOutboxDispatchPort(factory)

        first_batch = await port_a.lease_batch(
            dispatcher_id="dispatcher-a",
            now=NOW,
            lease_until=NOW + timedelta(seconds=10),
            batch_size=2,
        )

        assert {event.reference_id for event in first_batch} == {first_reference, second_reference}
        assert all(event.version == 2 for event in first_batch)
        second_batch = await port_b.lease_batch(
            dispatcher_id="dispatcher-b",
            now=NOW,
            lease_until=NOW + timedelta(seconds=10),
            batch_size=2,
        )
        assert [event.reference_id for event in second_batch] == [third_reference]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_outbox_absorbs_duplicate_delivery_after_lease_loss() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        await _reset_outbox(factory)
        tenant_id, _ = _tenant_ids()
        reference_id = uuid4()
        outbox_event_id = await _seed_event(factory, tenant_id=tenant_id, reference_id=reference_id)
        first_port = PostgresOutboxDispatchPort(factory)
        second_port = PostgresOutboxDispatchPort(factory)
        first_delivery = (
            await first_port.lease_batch(
                dispatcher_id="dispatcher-a",
                now=NOW,
                lease_until=NOW + timedelta(seconds=10),
                batch_size=1,
            )
        )[0]
        duplicate_delivery = (
            await second_port.lease_batch(
                dispatcher_id="dispatcher-b",
                now=NOW + timedelta(seconds=11),
                lease_until=NOW + timedelta(seconds=21),
                batch_size=1,
            )
        )[0]

        assert duplicate_delivery.outbox_event_id == outbox_event_id
        assert duplicate_delivery.reference_id == reference_id
        assert not await first_port.mark_dispatched(
            outbox_event_id=outbox_event_id,
            dispatcher_id="dispatcher-a",
            expected_version=first_delivery.version,
            now=NOW + timedelta(seconds=11),
        )
        assert await second_port.mark_dispatched(
            outbox_event_id=outbox_event_id,
            dispatcher_id="dispatcher-b",
            expected_version=duplicate_delivery.version,
            now=NOW + timedelta(seconds=12),
        )
        async with factory() as session:
            event = await session.get(OutboxEvent, outbox_event_id)
            assert event is not None
            assert event.status == OutboxStatus.DISPATCHED
            assert event.lease_owner is None
            assert event.lease_expires_at is None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_outbox_rejects_unredacted_dispatch_error_text() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        await _reset_outbox(factory)
        tenant_id, _ = _tenant_ids()
        reference_id = uuid4()
        outbox_event_id = await _seed_event(factory, tenant_id=tenant_id, reference_id=reference_id)
        port = PostgresOutboxDispatchPort(factory)
        leased = (
            await port.lease_batch(
                dispatcher_id="dispatcher-a",
                now=NOW,
                lease_until=NOW + timedelta(seconds=10),
                batch_size=1,
            )
        )[0]

        with pytest.raises(ValueError, match="stable error code"):
            await port.reschedule(
                outbox_event_id=outbox_event_id,
                dispatcher_id="dispatcher-a",
                expected_version=leased.version,
                error_code="connection refused at host=private.example",
                now=NOW + timedelta(seconds=1),
            )
        assert await port.reschedule(
            outbox_event_id=outbox_event_id,
            dispatcher_id="dispatcher-a",
            expected_version=leased.version,
            error_code="broker_unavailable",
            now=NOW + timedelta(seconds=1),
        )
        async with factory() as session:
            event = await session.get(OutboxEvent, outbox_event_id)
            assert event is not None
            assert event.status == OutboxStatus.RETRY_PENDING
            assert event.dispatch_error_code == "broker_unavailable"
    finally:
        await engine.dispose()
