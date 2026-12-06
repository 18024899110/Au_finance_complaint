import os
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.models.security import ActiveConfiguration, ConfigurationVersion


@pytest.mark.asyncio
async def test_global_configuration_version_and_activation_are_unique() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url is None:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    key = f"runtime.reliability.global-uniqueness.{uuid4()}"
    try:
        async with factory() as session, session.begin():
            first = ConfigurationVersion(
                key=key,
                version=1,
                schema_version="1",
                payload={},
                payload_hash="a" * 64,
                created_by=uuid4(),
            )
            session.add(first)
            await session.flush()

        async with factory() as session, session.begin():
            session.add(
                ConfigurationVersion(
                    key=key,
                    version=1,
                    schema_version="1",
                    payload={},
                    payload_hash="b" * 64,
                    created_by=uuid4(),
                )
            )
            with pytest.raises(IntegrityError):
                await session.flush()

        async with factory() as session, session.begin():
            second = ConfigurationVersion(
                key=key,
                version=2,
                schema_version="1",
                payload={},
                payload_hash="c" * 64,
                created_by=uuid4(),
            )
            session.add(second)
            await session.flush()
            session.add(ActiveConfiguration(key=key, configuration_version_id=first.configuration_version_id))
            await session.flush()
            session.add(ActiveConfiguration(key=key, configuration_version_id=second.configuration_version_id))
            with pytest.raises(IntegrityError):
                await session.flush()
    finally:
        await engine.dispose()
